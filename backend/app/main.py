from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from copy import deepcopy
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image, ImageDraw
import httpx

from . import __version__
from .algorithms import apply_event_distances, calculate_review_priority
from .classifier_contract import CLASSIFIER_CONTRACT_HASH
from .config import DEFAULT_PARAMETERS, LABELS, settings
from .db import Database, utc_now
from .exports import export_all, export_processing_log
from .inference import ClassifierClient, DistanceVlmClient, MockClassifierClient, ReportClient, deterministic_description
from .job_cleanup import purge_job_artifacts
from .parameter_usage import build_parameter_usage
from .model_service import NativeModelServiceSupervisor
from .models import EventPatch, JobParameters, JobState
from .ocr import PaddleDistanceOcr
from .pipeline import PipelineWorker
from .pipe_map import build_pipe_map, synchronize_event_label
from .statistics import build_category_statistics, ensure_event_defaults
from .runtime_config import runtime_config

settings.ensure_dirs()
db = Database(settings.db_path)
worker = PipelineWorker(db)
model_supervisor = NativeModelServiceSupervisor(Path(__file__).resolve().parents[2], settings.data_dir)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    db.initialize()
    for pending in db.pending_deletions():
        db.delete_job(pending["id"])
        purge_job_artifacts(pending["id"])
    worker.start()
    yield
    worker.stop()
    model_supervisor.stop()


API_CONTRACT_VERSION = 7
INSTANCE_ID = str(uuid.uuid4())
FEATURES = [
    "distance_retry", "export_reveal", "export_bundle", "analysis_defaults_snapshot",
    "hybrid_distance", "exact_classifier_contract", "gpu_ppocr_v6",
    "ocr_text_vlm_fallback", "structured_progress", "cancel_and_purge",
    "multimodal_distance_fusion", "trajectory_distance_resolution",
    "engineering_log_export", "pipe_map_scene_v2", "server_elapsed_time",
    "selective_class_analysis", "unified_temporal_profile", "editable_self_test_prompts",
    "deterministic_event_descriptions", "normal_event_disposition",
    "category_statistics", "scrollable_job_activity",
]

app = FastAPI(title="PipeDefect-VL API", version=__version__, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    public = {key: value for key, value in job.items() if key not in {"source_path"}}
    if public.get("state") == JobState.FAILED and not public.get("failure_report"):
        public["failure_report"] = {
            "code": "ANALYSIS_FAILED", "stage": "unknown", "service": "pipeline",
            "message": public.get("error") or "Analysis failed", "exception_type": "Unknown",
            "recoverable": True, "occurred_at": public.get("updated_at"), "checkpoint_available": False,
            "suggestions": ["Verify Model Deployment is Ready, then use Retry Analysis."],
            "technical_trace": public.get("error") or "No technical trace was recorded by this earlier application version.",
        }
    analysis = public.get("analysis")
    if analysis:
        for event in analysis.get("events", []):
            synchronize_event_label(event)
            ensure_event_defaults(event)
        analysis["pipe_map"] = build_pipe_map(
            analysis.get("events", []), analysis.get("frames", []),
            (analysis.get("video") or {}).get("end_distance_m"),
        )
        analysis["statistics"] = build_category_statistics(analysis.get("events", []))
    return public


def _job_api_activity(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Limit the global, credential-free API journal to this job's processing window."""
    started = job.get("processing_started_at") or job.get("created_at") or ""
    finished = job.get("processing_finished_at") or utc_now()
    return [row for row in db.list_api_activity(200) if started <= str(row.get("created_at", "")) <= finished]


ACTIVE_ANALYSIS_STATES = {
    JobState.UPLOADED, JobState.PREPROCESSING, JobState.CLASSIFYING,
    JobState.MERGING, JobState.GENERATING,
}


def _settings_payload() -> dict[str, Any]:
    value = runtime_config.public()
    active = sum(1 for job in db.list_jobs() if job["state"] in ACTIVE_ANALYSIS_STATES)
    value["locks"] = {"analysis_parameters": active > 0, "active_analysis_jobs": active}
    return value


def _api_error(status: int, code: str, message: str, details: Any = None) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message, "details": details})


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = deepcopy(value)
    return merged


def _parameter_diff(base: Any, current: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(base, dict) and isinstance(current, dict):
        result: dict[str, Any] = {}
        for key in sorted(set(base) | set(current)):
            path = f"{prefix}.{key}" if prefix else key
            if key not in base or key not in current:
                result[path] = current.get(key)
            else:
                result.update(_parameter_diff(base[key], current[key], path))
        return result
    return {} if base == current else {prefix: current}


def _get_job(job_id: str) -> dict[str, Any]:
    job = db.get_job(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/api/health")
def health() -> dict[str, Any]:
    services = runtime_config.public()["services"]
    api_mode_ready = bool(services["classifier"]["url"])
    return {
        "status": "ok" if settings.inference_mode == "mock" or api_mode_ready else "configuration_required",
        "version": __version__,
        "app_version": __version__,
        "api_contract_version": API_CONTRACT_VERSION,
        "classifier_contract_hash": CLASSIFIER_CONTRACT_HASH,
        "instance_id": INSTANCE_ID,
        "features": FEATURES,
        "inference_mode": settings.inference_mode,
        "classifier": {
            "configured": api_mode_ready,
            "enabled": bool(services["classifier"].get("enabled")),
            "url": services["classifier"]["url"],
            "model": services["classifier"]["model"],
        },
        "report_model": {
            "configured": bool(services["report"]["url"]),
            "enabled": bool(services["report"].get("enabled")),
            "url": services["report"]["url"],
            "model": services["report"]["model"],
            "fallback": "deterministic template",
        },
        "distance_model": {
            "configured": bool(services["distance"]["url"]),
            "enabled": bool(services["distance"].get("enabled")),
            "url": services["distance"]["url"],
            "model": services["distance"]["model"],
            "strategy": "confirmed event frames only",
        },
    }


@app.get("/api/config")
def config() -> dict[str, Any]:
    services = runtime_config.public()["services"]
    checkpoint_warning = "8460" in services["classifier"]["model"]
    defaults = runtime_config.analysis_defaults()
    return {
        "labels": LABELS,
        "default_parameters": defaults,
        "models": {
            "classifier": [{"id": services["classifier"]["model"], "name": services["classifier"]["model"], "warning": "Fallback checkpoint-8460 is not for production" if checkpoint_warning else None}],
            "report": [{"id": services["report"]["model"], "name": services["report"]["model"]}],
            "distance": [{"id": services["distance"]["model"], "name": services["distance"]["model"]}],
        },
        "accepted_video_types": [".mp4", ".mov", ".mkv", ".avi", ".webm"],
    }


@app.get("/api/system/settings")
def get_runtime_settings() -> dict[str, Any]:
    return _settings_payload()


@app.put("/api/system/settings")
def update_runtime_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        current = runtime_config.read()
        active = [job for job in db.list_jobs() if job["state"] in ACTIVE_ANALYSIS_STATES]
        if active and payload.get("analysis_parameters") != current.get("analysis_parameters"):
            raise _api_error(
                409, "ANALYSIS_SETTINGS_LOCKED",
                "Analysis defaults cannot be changed while an analysis is running.",
                {"active_job_ids": [job["id"] for job in active]},
            )
        runtime_config.update(payload)
        return _settings_payload()
    except HTTPException:
        raise
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/system/prompts/reset")
def reset_prompts(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    try:
        names = payload.get("names")
        if names is not None and not isinstance(names, list):
            raise ValueError("names must be an array")
        return runtime_config.reset_prompts(names)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc


MODEL_SERVICE_URL = "http://127.0.0.1:8001"
REQUIRED_MODEL_ENDPOINTS = {"/health", "/v1/models", "/v1/classify", "/v1/chat/completions", "/v1/vision"}


async def _probe_unified_model_service() -> dict[str, Any]:
    result: dict[str, Any] = {
        "url": MODEL_SERVICE_URL,
        "reachable": False,
        "contract_valid": False,
        "ready": False,
        "health": None,
        "models": [],
        "endpoints": [],
        "error": "",
    }
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            health_response, models_response, openapi_response = await asyncio.gather(
                client.get(f"{MODEL_SERVICE_URL}/health"),
                client.get(f"{MODEL_SERVICE_URL}/v1/models"),
                client.get(f"{MODEL_SERVICE_URL}/openapi.json"),
            )
        health_response.raise_for_status()
        models_response.raise_for_status()
        openapi_response.raise_for_status()
        health = health_response.json()
        models_payload = models_response.json()
        openapi = openapi_response.json()
        endpoints = sorted(openapi.get("paths", {}).keys())
        model_ids = [item.get("id") for item in models_payload.get("data", []) if isinstance(item, dict) and item.get("id")]
        contract_valid = REQUIRED_MODEL_ENDPOINTS.issubset(endpoints)
        expected_models = {"Qwen3.5-2B-LoRA-classifier", "Qwen3.5-2B"}
        result.update(
            {
                "reachable": True,
                "contract_valid": contract_valid,
                "ready": health.get("status") == "ok" and contract_valid and expected_models.issubset(model_ids),
                "health": health,
                "models": model_ids,
                "endpoints": endpoints,
            }
        )
        if not contract_valid:
            missing = sorted(REQUIRED_MODEL_ENDPOINTS - set(endpoints))
            result["error"] = f"Model API is missing required endpoints: {', '.join(missing)}"
        elif not expected_models.issubset(model_ids):
            result["error"] = "Model API does not advertise both the LoRA classifier and base language model"
    except (httpx.HTTPError, ValueError, TypeError, json.JSONDecodeError) as exc:
        result["error"] = f"Model service is not reachable: {type(exc).__name__}"
    return result


def _unified_settings_payload(*, enabled: bool, base_model_path: str | None = None, adapter_path: str | None = None) -> dict[str, Any]:
    current = runtime_config.read()["services"]
    return {
        "services": {
            "classifier": {
                **current["classifier"],
                "url": MODEL_SERVICE_URL,
                "provider": "native",
                "enabled": enabled,
                "base_model_path": base_model_path or current["classifier"].get("base_model_path", ""),
                "adapter_path": adapter_path or current["classifier"].get("adapter_path", ""),
            },
            "report": {
                **current["report"],
                "url": MODEL_SERVICE_URL,
                "provider": "native",
                "enabled": enabled,
                "base_model_path": base_model_path or current["report"].get("base_model_path", ""),
            },
            "distance": {
                **current["distance"],
                "url": MODEL_SERVICE_URL,
                "provider": "native",
                "enabled": enabled,
                "base_model_path": base_model_path or current["distance"].get("base_model_path", ""),
            },
        }
    }


def _deployment_connected() -> bool:
    services = runtime_config.read()["services"]
    return all(bool(value.get("enabled")) and value.get("url") == MODEL_SERVICE_URL for value in services.values())


async def _deployment_status() -> dict[str, Any]:
    probe = await _probe_unified_model_service()
    process = model_supervisor.process_status()
    connected = _deployment_connected()
    if connected and not probe["ready"] and not process["running"]:
        runtime_config.update(_unified_settings_payload(enabled=False))
        connected = False
    if probe["ready"] and model_supervisor.requested and not connected:
        runtime_config.update(_unified_settings_payload(enabled=True))
        connected = True
    if probe["ready"]:
        state = "ready" if connected else "available"
    elif process["running"]:
        state = "starting"
    elif process["owned"] and process["exit_code"] not in {None, 0}:
        state = "error"
    else:
        state = "offline"
    return {
        **probe,
        "state": state,
        "connected": connected,
        "process": process,
        # A healthy external or newly restarted service supersedes any stale
        # launcher error retained from an earlier failed process.
        "last_error": "" if probe["ready"] else (model_supervisor.last_error or probe["error"]),
        "required_endpoints": sorted(REQUIRED_MODEL_ENDPOINTS),
    }


@app.get("/api/system/model-deployment/status")
async def model_deployment_status() -> dict[str, Any]:
    return await _deployment_status()


@app.post("/api/system/model-deployment/start")
async def start_model_deployment(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    model_supervisor.requested = True
    probe = await _probe_unified_model_service()
    if probe["reachable"] and not probe["contract_valid"]:
        model_supervisor.requested = False
        raise HTTPException(409, probe["error"])
    if probe["ready"]:
        saved = runtime_config.update(
            _unified_settings_payload(
                enabled=True,
                base_model_path=str(payload.get("base_model_path", "")).strip() or None,
                adapter_path=str(payload.get("adapter_path", "")).strip() or None,
            )
        )
        db.record_api_activity("deployment", "connect_model_service", "success", 0, "Compatible localhost:8001 service connected")
        return {**(await _deployment_status()), "settings": saved, "message": "Model service is ready and all inference capabilities are enabled."}

    base_model_path = str(payload.get("base_model_path", "")).strip() or str(settings.base_model_dir)
    adapter_path = str(payload.get("adapter_path", "")).strip() or str(settings.classifier_root / "checkpoint-8460")
    if not (Path(base_model_path) / "config.json").is_file():
        model_supervisor.requested = False
        raise HTTPException(422, f"Base model config not found: {Path(base_model_path) / 'config.json'}")
    for filename in ("adapter_config.json", "adapter_model.safetensors"):
        if not (Path(adapter_path) / filename).is_file():
            model_supervisor.requested = False
            raise HTTPException(422, f"Classifier adapter file not found: {Path(adapter_path) / filename}")
    started = time.perf_counter()
    try:
        pid = model_supervisor.start(base_model_path=base_model_path, adapter_path=adapter_path, port=8001)
    except RuntimeError as exc:
        model_supervisor.requested = False
        db.record_api_activity("deployment", "start_model_service", "error", round((time.perf_counter() - started) * 1000), str(exc))
        raise HTTPException(503, str(exc)) from exc
    runtime_config.update(_unified_settings_payload(enabled=False, base_model_path=base_model_path, adapter_path=adapter_path))
    db.record_api_activity("deployment", "start_model_service", "success", round((time.perf_counter() - started) * 1000), f"PID {pid}")
    return {**(await _deployment_status()), "message": "Uvicorn started. Waiting for Qwen3.5 and the LoRA classifier to load."}


@app.post("/api/system/model-deployment/stop")
async def stop_model_deployment() -> dict[str, Any]:
    owned = model_supervisor.stop()
    saved = runtime_config.update(_unified_settings_payload(enabled=False))
    db.record_api_activity("deployment", "stop_model_service" if owned else "disconnect_model_service", "success", 0)
    return {
        **(await _deployment_status()),
        "settings": saved,
        "message": "App-managed model service stopped." if owned else "Model service disconnected. The externally managed process was left running.",
    }


@app.get("/api/system/model-deployment/logs")
def model_deployment_logs() -> dict[str, Any]:
    return {"lines": model_supervisor.log_tail(), "path": str(model_supervisor.log_path)}


@app.post("/api/system/test-api/{service}")
async def test_api(service: str, draft: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    if service not in {"classifier", "report", "distance"}:
        raise HTTPException(404, "Unknown API service")
    temporary_path: Path | None = None
    configured = runtime_config.service(service) if service in {"classifier", "report", "distance"} else {}
    draft = draft or {}
    url = str(draft.get("url", configured.get("url", ""))).strip().rstrip("/")
    model = str(draft.get("model", configured.get("model", ""))).strip()
    token = str(draft.get("token") or configured.get("token", ""))
    enabled = bool(configured.get("enabled"))
    started = time.perf_counter()
    activity_status = "error"
    activity_message = ""
    try:
        if not enabled:
            raise RuntimeError("Enable this model before testing its API")
        if service == "report":
            result = await ReportClient(url=url, model=model, token=token).test_connection(runtime_config.read()["self_test_prompts"]["report"])
            activity_status = "success"
            return result
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as handle:
            temporary_path = Path(handle.name)
        image = Image.new("RGB", (640, 360), "#162630")
        draw = ImageDraw.Draw(image)
        draw.rectangle((350, 285, 625, 345), fill="black")
        draw.text((375, 300), "5.3 m", fill="white")
        image.save(temporary_path, "JPEG", quality=92)
        if service == "classifier":
            if settings.inference_mode == "mock" and not url:
                started = asyncio.get_running_loop().time()
                probabilities, provenance = await MockClassifierClient().classify(temporary_path)
                activity_status = "success"
                return {
                    "ok": True,
                    "service": "classifier",
                    "message": "Mock classifier returned 17 valid probabilities.",
                    "latency_ms": round((asyncio.get_running_loop().time() - started) * 1000),
                    "model": provenance["model"],
                    "details": {"probability_count": len(probabilities), "mode": "mock"},
                }
            if not url:
                raise RuntimeError("Classifier API is not configured")
            result = await ClassifierClient(url=url, model=model, token=token).test_connection(temporary_path)
            result["details"]["self_test_expectation"] = runtime_config.read()["self_test_prompts"]["classifier"]
            activity_status = "success"
            return result
        if not url:
            raise RuntimeError("Distance vision API is not configured")
        result = await DistanceVlmClient(url=url, model=model, token=token).test_connection(temporary_path, runtime_config.read()["self_test_prompts"]["distance"])
        ocr_parameters = JobParameters.model_validate(runtime_config.analysis_defaults()).model_dump()
        ocr_reading = await asyncio.to_thread(PaddleDistanceOcr().read, temporary_path, ocr_parameters)
        gpu_attempt = next((attempt for attempt in ocr_reading.get("attempt_log", []) if attempt.get("engine") == "ppocr_v6_gpu"), None)
        result["details"]["ocr"] = {
            "model": (gpu_attempt or {}).get("model", ocr_parameters["distance_vlm"]["ocr_model"]),
            "device": (gpu_attempt or {}).get("device"), "gpu_verified": bool(gpu_attempt and gpu_attempt.get("device") == "gpu:0"),
            "distance_m": ocr_reading.get("distance_m"), "degraded": bool(ocr_reading.get("degraded")),
            "reason": ocr_reading.get("reason"),
        }
        if not result["details"]["ocr"]["gpu_verified"]:
            result["ok"] = False
            result["message"] = "Vision contract passed, but PP-OCRv6 GPU validation failed. Install or restart the OCR worker."
        activity_status = "success" if result.get("ok") else "warning"
        return result
    except Exception as exc:
        activity_message = str(exc)
        return {
            "ok": False,
            "service": service,
            "message": str(exc),
            "latency_ms": None,
            "model": {
                "classifier": model,
                "report": model,
                "distance": model,
            }[service],
            "details": {},
        }
    finally:
        db.record_api_activity(service, "test_api", activity_status, round((time.perf_counter() - started) * 1000), activity_message)
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _model_control_payload(service: str, draft: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    configured = runtime_config.service(service)
    candidate = {**configured, **(draft or {})}
    return configured, candidate


@app.post("/api/system/models/{service}/validate")
def validate_model_configuration(service: str, draft: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    if service not in {"classifier", "report", "distance"}:
        raise HTTPException(404, "Unknown model service")
    _, candidate = _model_control_payload(service, draft)
    errors: list[str] = []
    if candidate.get("provider") == "native":
        base = Path(str(candidate.get("base_model_path", "")))
        if not (base / "config.json").is_file():
            errors.append(f"Base model config not found: {base / 'config.json'}")
        if service == "classifier":
            adapter = Path(str(candidate.get("adapter_path", "")))
            for filename in ("adapter_config.json", "adapter_model.safetensors"):
                if not (adapter / filename).is_file():
                    errors.append(f"Adapter file not found: {adapter / filename}")
            adapter_config_path = adapter / "adapter_config.json"
            if adapter_config_path.is_file():
                adapter_config = json.loads(adapter_config_path.read_text(encoding="utf-8"))
                if adapter_config.get("task_type") != "SEQ_CLS" or "score" not in adapter_config.get("modules_to_save", []):
                    errors.append("Adapter must be a SEQ_CLS LoRA containing the score head")
    if not str(candidate.get("url", "")).strip() and not (settings.inference_mode == "mock" and service == "classifier"):
        errors.append("API base URL is required")
    return {"ok": not errors, "service": service, "errors": errors, "checked": {"provider": candidate.get("provider"), "base_model_path": candidate.get("base_model_path"), "adapter_path": candidate.get("adapter_path")}}


@app.post("/api/system/models/{service}/enable")
async def enable_model(service: str, draft: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    if service not in {"classifier", "report", "distance"}:
        raise HTTPException(404, "Unknown model service")
    configured, candidate = _model_control_payload(service, draft)
    validation = validate_model_configuration(service, candidate)
    if not validation["ok"]:
        raise HTTPException(422, "; ".join(validation["errors"]))
    started = time.perf_counter()
    try:
        if settings.inference_mode == "mock" and service == "classifier" and not candidate.get("url"):
            remote = {"provider": "mock", "message": "Deterministic development classifier enabled."}
        elif candidate.get("provider") == "native":
            control = {
                "base_model_path": candidate.get("base_model_path"),
                "adapter_path": candidate.get("adapter_path", ""),
                "model": candidate.get("model"),
                "device": "cuda",
                "dtype": "bfloat16",
            }
            async with httpx.AsyncClient(timeout=600) as client:
                response = await client.post(f"{str(candidate['url']).rstrip('/')}/admin/models/{service}/enable", json=control)
            if response.is_error:
                raise RuntimeError(f"Native model service returned HTTP {response.status_code}: {response.text[:300]}")
            remote = response.json()
        else:
            remote = {"provider": "external", "message": "External endpoint enabled; use Test API to verify its contract."}
        saved = runtime_config.update({"services": {service: {**candidate, "enabled": True}}})
        db.record_api_activity(service, "enable_model", "success", round((time.perf_counter() - started) * 1000))
        return {"ok": True, "service": service, "settings": saved["services"][service], "remote": remote}
    except Exception as exc:
        runtime_config.update({"services": {service: {**configured, "enabled": False}}})
        db.record_api_activity(service, "enable_model", "error", round((time.perf_counter() - started) * 1000), str(exc))
        raise HTTPException(503, f"Model could not be enabled: {exc}") from exc


@app.post("/api/system/models/{service}/disable")
async def disable_model(service: str) -> dict[str, Any]:
    if service not in {"classifier", "report", "distance"}:
        raise HTTPException(404, "Unknown model service")
    configured = runtime_config.service(service)
    started = time.perf_counter()
    warning = ""
    if configured.get("provider") == "native" and configured.get("url"):
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                await client.post(f"{str(configured['url']).rstrip('/')}/admin/models/{service}/disable")
        except httpx.HTTPError as exc:
            warning = f"Remote unload was unavailable: {exc}"
    saved = runtime_config.update({"services": {service: {**configured, "enabled": False}}})
    db.record_api_activity(service, "disable_model", "warning" if warning else "success", round((time.perf_counter() - started) * 1000), warning)
    return {"ok": True, "service": service, "settings": saved["services"][service], "warning": warning}


@app.get("/api/system/models/status")
async def model_status() -> dict[str, Any]:
    result: dict[str, Any] = {}
    for service in ("classifier", "report", "distance"):
        configured = runtime_config.service(service)
        remote: dict[str, Any] | None = None
        if configured.get("url"):
            try:
                async with httpx.AsyncClient(timeout=2) as client:
                    response = await client.get(f"{str(configured['url']).rstrip('/')}/health")
                if response.is_success:
                    remote = response.json()
            except (httpx.HTTPError, ValueError):
                pass
        result[service] = {"enabled": bool(configured.get("enabled")), "provider": configured.get("provider"), "reachable": remote is not None, "remote": remote}
    return result


@app.get("/api/system/api-activity")
def api_activity(limit: int = 100) -> list[dict[str, Any]]:
    return db.list_api_activity(limit)


@app.get("/api/manuals/{language}")
def download_manual(language: str) -> FileResponse:
    filenames = {"en": "PipeDefect-VL_User_Manual_EN.docx", "zh": "PipeDefect-VL_用户手册_ZH.docx"}
    if language not in filenames:
        raise HTTPException(404, "Manual language not found")
    path = settings.data_dir.parent / "docs" / filenames[language]
    if not path.is_file():
        raise HTTPException(404, "Manual file has not been generated")
    return FileResponse(path, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", filename=filenames[language])


@app.post("/api/jobs", status_code=201)
async def create_job(
    video: UploadFile = File(...),
    metadata: str = Form(...),
    parameters: str = Form(...),
) -> dict[str, Any]:
    suffix = Path(video.filename or "video.mp4").suffix.lower()
    if suffix not in {".mp4", ".mov", ".mkv", ".avi", ".webm"}:
        raise HTTPException(415, "Unsupported video format")
    try:
        metadata_payload = json.loads(metadata)
        requested_parameters = json.loads(parameters)
        if not isinstance(requested_parameters, dict):
            raise ValueError("parameters must be an object")
        runtime_defaults = runtime_config.analysis_defaults()
        requested_revision = int(requested_parameters.get("config_revision", runtime_defaults["config_revision"]))
        if requested_revision != int(runtime_defaults["config_revision"]):
            raise _api_error(
                409, "CONFIG_REVISION_CHANGED",
                "Analysis defaults changed while the upload dialog was open. Refresh the defaults and confirm the parameters again.",
                {"requested_revision": requested_revision, "current_revision": runtime_defaults["config_revision"]},
            )
        allowed = {key: value for key, value in requested_parameters.items() if key in DEFAULT_PARAMETERS}
        effective_parameters = _deep_merge(runtime_defaults, allowed)
        effective_parameters["performance"]["classifier_batch_size"] = int(effective_parameters["batch_size"])
        effective_parameters["classifier_contract_hash"] = CLASSIFIER_CONTRACT_HASH
        parameter_payload = JobParameters.model_validate(effective_parameters).model_dump()
    except HTTPException:
        raise
    except Exception as exc:
        raise _api_error(422, "INVALID_UPLOAD_CONFIGURATION", "The analysis parameters are invalid.", {"reason": str(exc)}) from exc
    name = str(metadata_payload.get("name", "")).strip()
    if not name:
        raise HTTPException(422, "Job name is required")
    job_id = str(uuid.uuid4())
    upload_dir = settings.uploads_dir / job_id
    upload_dir.mkdir(parents=True)
    destination = upload_dir / f"source{suffix}"
    digest = hashlib.sha256()
    total = 0
    with destination.open("wb") as output:
        while chunk := await video.read(1024 * 1024):
            total += len(chunk)
            if total > 20 * 1024 * 1024 * 1024:
                output.close()
                destination.unlink(missing_ok=True)
                raise HTTPException(413, "Video exceeds the 20 GB local limit")
            digest.update(chunk)
            output.write(chunk)
    provenance = {
        "application_version": __version__,
        "created_at": utc_now(),
        "source_sha256": digest.hexdigest(),
        "parameter_snapshot_immutable": True,
        "source_config_revision": parameter_payload["config_revision"],
        "default_parameter_sha256": hashlib.sha256(json.dumps(runtime_defaults, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest(),
        "parameter_overrides": _parameter_diff(runtime_defaults, parameter_payload),
    }
    job = db.create_job(
        {
            "id": job_id,
            "name": name,
            "state": JobState.UPLOADED,
            "source_filename": video.filename or destination.name,
            "source_path": str(destination),
            "source_checksum": digest.hexdigest(),
            "metadata": metadata_payload,
            "parameters": parameter_payload,
            "provenance": provenance,
            "parameter_usage": build_parameter_usage(parameter_payload),
        }
    )
    return _public_job(job)


@app.get("/api/jobs")
def list_jobs() -> list[dict[str, Any]]:
    return [_public_job(job) for job in db.list_jobs()]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    return _public_job(_get_job(job_id))


@app.get("/api/jobs/{job_id}/revisions")
def get_job_revisions(job_id: str) -> list[dict[str, Any]]:
    _get_job(job_id)
    return db.list_revisions(job_id)


@app.post("/api/jobs/{job_id}/reanalyze")
def reanalyze_job(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] == JobState.FAILED:
        provenance = {**(job.get("provenance") or {}), "recovery_requested_at": utc_now()}
        updated = db.update_job(
            job_id, provenance=provenance, state=JobState.UPLOADED,
            progress=0, stage_message="Queued for recovery; validated checkpoints will be reused",
            error=None, failure_report=None, cancel_requested=False, approved_at=None,
        )
        return _public_job(updated)
    if job["state"] != JobState.REVIEW_REQUIRED:
        raise HTTPException(409, detail={"code": "REANALYSIS_LOCKED", "message": "Only failed or unapproved review tasks can be re-analyzed", "details": {"state": job["state"]}})
    revision = len(db.list_revisions(job_id)) + 1
    work_dir = settings.jobs_dir / job_id
    revision_dir = work_dir / "revisions" / f"revision-{revision:03d}"
    revision_dir.mkdir(parents=True, exist_ok=True)
    for name in ("frames", "analysis.json"):
        source = work_dir / name
        if source.exists():
            shutil.move(str(source), str(revision_dir / name))
    archived_revision = db.archive_revision(job, str(revision_dir))
    latest = runtime_config.analysis_defaults()
    parameters = json.loads(json.dumps(job["parameters"]))
    parameters.update(latest)
    parameters["batch_size"] = int(latest["performance"]["classifier_batch_size"])
    parameters["classifier_contract_hash"] = CLASSIFIER_CONTRACT_HASH
    validated_parameters = JobParameters.model_validate(parameters).model_dump()
    provenance = {**(job.get("provenance") or {}), "previous_revision": archived_revision, "config_revision": latest["config_revision"], "reanalyzed_at": utc_now()}
    updated = db.update_job(
        job_id, parameters=validated_parameters, parameter_usage=build_parameter_usage(validated_parameters), analysis=None,
        provenance=provenance, state=JobState.UPLOADED, progress=0, stage_message="Queued with updated configuration",
        error=None, cancel_requested=False, approved_at=None,
        failure_report=None,
    )
    return _public_job(updated)


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    terminal_states = {JobState.REVIEW_REQUIRED, JobState.APPROVED, JobState.EXPORTED, JobState.FAILED, JobState.CANCELLED}
    if job["state"] not in terminal_states:
        raise HTTPException(409, "Cancel processing and wait for a terminal state before deleting this job")
    if not db.delete_job(job_id):
        raise HTTPException(404, "Job not found")
    purge_job_artifacts(job_id)
    return {"deleted": True, "id": job_id}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] in {JobState.APPROVED, JobState.EXPORTED, JobState.CANCELLED, JobState.FAILED}:
        raise HTTPException(409, f"A {job['state']} job cannot be cancelled")
    return _public_job(db.update_job(job_id, cancel_requested=True, stage_message="Cancellation requested"))


@app.post("/api/jobs/{job_id}/cancel-and-delete", status_code=202)
def cancel_and_delete_job(job_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if payload.get("confirmed") is not True:
        raise _api_error(422, "CONFIRMATION_REQUIRED", "Explicit confirmation is required to cancel and permanently delete this project.", {})
    job = _get_job(job_id)
    if job["state"] in {JobState.APPROVED, JobState.EXPORTED}:
        raise _api_error(409, "CANCEL_DELETE_LOCKED", "Approved or exported analyses must be deleted from the Reports or Jobs page.", {"state": job["state"]})
    if job["state"] == JobState.UPLOADED:
        db.delete_job(job_id)
        removed = purge_job_artifacts(job_id)
        return {"id": job_id, "status": "deleted", "removed": removed}
    if job["state"] in {JobState.FAILED, JobState.CANCELLED, JobState.REVIEW_REQUIRED}:
        db.delete_job(job_id)
        removed = purge_job_artifacts(job_id)
        return {"id": job_id, "status": "deleted", "removed": removed}
    updated = db.update_job(
        job_id,
        cancel_requested=True,
        delete_after_cancel=True,
        deletion_requested_at=utc_now(),
        stage_message="Cancellation and project deletion requested",
        progress_detail={
            **(job.get("progress_detail") or {}),
            "status": "deletion_pending",
            "message": "Waiting for the current inference boundary before permanent cleanup",
            "updated_at": utc_now(),
        },
    )
    return {"id": job_id, "status": "deletion_pending", "job": _public_job(updated)}


@app.get("/api/jobs/{job_id}/events")
def get_events(job_id: str) -> list[dict[str, Any]]:
    job = _get_job(job_id)
    return (job["analysis"] or {}).get("events", [])


@app.get("/api/jobs/{job_id}/activity")
def get_job_activity(job_id: str, limit: int = 200, before_id: int | None = None) -> dict[str, Any]:
    _get_job(job_id)
    if not 1 <= limit <= 200:
        raise _api_error(422, "INVALID_ACTIVITY_LIMIT", "Activity limit must be between 1 and 200.", {"limit": limit})
    if before_id is not None and before_id < 1:
        raise _api_error(422, "INVALID_ACTIVITY_CURSOR", "Activity cursor must be a positive integer.", {"before_id": before_id})
    return db.page_job_activity(job_id, limit=limit, before_id=before_id)


@app.patch("/api/jobs/{job_id}/events/{event_id}")
def patch_event(job_id: str, event_id: str, patch: EventPatch) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] not in {JobState.REVIEW_REQUIRED}:
        raise HTTPException(409, "Only jobs awaiting review can be edited")
    analysis = job["analysis"] or {}
    event = next((item for item in analysis.get("events", []) if item["id"] == event_id), None)
    if event is None:
        raise HTTPException(404, "Event not found")
    changes = patch.model_dump(exclude_unset=True)
    if changes.get("label_code") and changes["label_code"] not in {item["code"] for item in LABELS}:
        raise HTTPException(422, "Unknown label code")
    ensure_event_defaults(event)
    previous_disposition = event["disposition"]
    previous_label = event.get("label_code")
    requested_disposition = changes.get("disposition", previous_disposition)
    reason = str(changes.get("disposition_reason", event.get("disposition_reason", ""))).strip()
    if requested_disposition == "normal" and not reason:
        raise _api_error(422, "DISPOSITION_REASON_REQUIRED", "Explain why this AI candidate is being excluded as normal.", {"event_id": event_id})
    event.update(changes)
    synchronize_event_label(event)
    if previous_label != event.get("label_code"):
        event.update(deterministic_description(event))
    if requested_disposition != previous_disposition:
        event["disposition"] = requested_disposition
        event["disposition_reason"] = reason
        event.setdefault("disposition_audit", []).append({
            "from": previous_disposition,
            "to": requested_disposition,
            "reason": reason,
            "operator": str(job.get("metadata", {}).get("operator") or "Local operator"),
            "changed_at": utc_now(),
            "model_label_code": event.get("model_label_code"),
            "effective_label_code": event.get("label_code"),
        })
        if requested_disposition == "normal":
            event["reviewed"] = True
            event["review_method"] = "operator_false_positive_exclusion"
            event["reviewed_at"] = utc_now()
        elif "reviewed" not in changes:
            event["reviewed"] = False
    if "start_distance_m" in changes or "end_distance_m" in changes:
        event["distance_source"] = "operator"
        event["distance_status"] = "confirmed" if event.get("start_distance_m") is not None else "unknown"
        event["distance_confidence"] = 1.0 if event.get("start_distance_m") is not None else None
        event.setdefault("distance_audit", []).append({
            "source": "operator", "changed_at": utc_now(),
            "start_distance_m": event.get("start_distance_m"), "end_distance_m": event.get("end_distance_m"),
        })
    if event["end_time_s"] < event["start_time_s"]:
        raise HTTPException(422, "Event end time must not precede start time")
    analysis["pipe_map"] = build_pipe_map(analysis.get("events", []), analysis.get("frames", []), (analysis.get("video") or {}).get("end_distance_m"))
    analysis["statistics"] = build_category_statistics(analysis.get("events", []))
    updated = db.update_job(job_id, analysis=analysis)
    return next(item for item in updated["analysis"]["events"] if item["id"] == event_id)


async def _retry_event_distance(job: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    if event.get("distance_source") == "operator":
        raise _api_error(409, "MANUAL_DISTANCE_PROTECTED", "An operator-entered distance cannot be overwritten by an automatic retry.", {"event_id": event["id"]})
    service = runtime_config.service("distance")
    if not service.get("enabled") or not service.get("url"):
        raise _api_error(503, "DISTANCE_API_UNAVAILABLE", "Enable and verify the Distance Vision API before retrying.", {"service": "distance"})
    analysis = job.get("analysis") or {}
    frame_by_id = {frame["id"]: frame for frame in analysis.get("frames", [])}
    previous_frame_ids = [frame_id for frame_id in event.get("distance_frame_ids", []) if frame_id in frame_by_id]
    midpoint = (float(event.get("start_time_s", 0)) + float(event.get("end_time_s", 0))) / 2
    additional = int(job["parameters"]["distance_vlm"].get("additional_candidate_frames", 2))
    ranked = sorted(
        (frame for frame in frame_by_id.values() if frame["id"] not in previous_frame_ids),
        key=lambda frame: (abs(float(frame.get("time_s", 0)) - midpoint), -float(frame.get("sharpness", 0)), frame["id"]),
    )
    frame_ids = previous_frame_ids + [frame["id"] for frame in ranked[:additional]]
    if not frame_ids:
        raise _api_error(422, "NO_DISTANCE_CANDIDATES", "No saved candidate frames are available for this event.", {"event_id": event["id"]})
    client = DistanceVlmClient()
    started = time.perf_counter()
    results = await client.read_many(
        [settings.jobs_dir / job["id"] / "frames" / f"{frame_id}.jpg" for frame_id in frame_ids],
        job["parameters"],
    )
    readings = [
        {**reading, "frame_id": frame_id, "time_s": frame_by_id[frame_id]["time_s"], "event_id": event["id"], "retry": True}
        for frame_id, reading in zip(frame_ids, results, strict=True)
    ]
    apply_event_distances(
        event, readings,
        min_consensus_frames=int(job["parameters"]["distance_vlm"].get("min_consensus_frames", 2)),
        tolerance_m=float(job["parameters"]["distance_vlm"].get("consensus_tolerance_m", 0.2)),
        single_engine_consensus_frames=int(job["parameters"]["distance_vlm"].get("single_engine_consensus_frames", 3)),
        max_crawler_speed_mps=float(job["parameters"]["distance_vlm"].get("max_crawler_speed_mps", 3.0)),
    )
    calculate_review_priority(event, job["parameters"])
    attempt_logs = [attempt for reading in readings for attempt in reading.get("attempt_log", [])]
    previous_audits = list(event.get("distance_retry_audit") or [])
    previous_counts = {
        "ocr_attempts": sum(int(item.get("ocr_attempts", 0)) for item in previous_audits),
        "vlm_image_requests": sum(int(item.get("vlm_image_requests", item.get("vlm_requests", 0))) for item in previous_audits),
        "vlm_text_requests": sum(int(item.get("vlm_text_requests", 0)) for item in previous_audits),
        "vlm_fusion_requests": sum(int(item.get("vlm_fusion_requests", 0)) for item in previous_audits),
    }
    attempt_id = str(uuid.uuid4())
    audit = {
        "attempt_id": attempt_id, "retried_at": utc_now(), "previous_candidate_frames": previous_frame_ids,
        "new_candidate_frames": frame_ids, "candidate_frames": frame_ids,
        "result": event.get("distance_status", "unknown"),
        "ocr_attempts": sum(1 for attempt in attempt_logs if str(attempt.get("engine", "")).startswith(("ocr", "ppocr"))),
        "vlm_image_requests": sum(1 for attempt in attempt_logs if attempt.get("engine") == "vlm"),
        "vlm_text_requests": sum(1 for attempt in attempt_logs if attempt.get("engine") == "vlm_text"),
        "vlm_fusion_requests": sum(1 for attempt in attempt_logs if attempt.get("engine") == "vlm_fusion"),
        "consensus_frame_ids": event.get("distance_consensus_frame_ids", []),
        "rejection_reasons": sorted({str(reading.get("reason")) for reading in readings if reading.get("reason")}),
        "previous_call_counts": previous_counts,
    }
    audit["total_call_counts"] = {
        key: previous_counts[key] + int(audit[key]) for key in previous_counts
    }
    event.setdefault("distance_retry_audit", []).append(audit)
    event["distance_frame_ids"] = frame_ids
    db.record_api_activity(
        "distance", f"retry_distance[{event['id']}]",
        "success" if event.get("distance_status") == "confirmed" else "warning",
        round((time.perf_counter() - started) * 1000), event.get("distance_status", "unknown"),
    )
    return audit


@app.post("/api/jobs/{job_id}/events/{event_id}/retry-distance")
async def retry_event_distance(job_id: str, event_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] != JobState.REVIEW_REQUIRED:
        raise _api_error(409, "DISTANCE_RETRY_LOCKED", "Distance can only be retried before approval.", {"state": job["state"]})
    analysis = job.get("analysis") or {}
    event = next((item for item in analysis.get("events", []) if item["id"] == event_id), None)
    if event is None:
        raise _api_error(404, "EVENT_NOT_FOUND", "Event not found.", {"event_id": event_id})
    audit = await _retry_event_distance(job, event)
    previous = [item for item in analysis.get("distance_readings", []) if item.get("event_id") != event_id]
    analysis["distance_readings"] = previous + event.get("distance_readings", [])
    analysis["pipe_map"] = build_pipe_map(analysis.get("events", []), analysis.get("frames", []), (analysis.get("video") or {}).get("end_distance_m"))
    analysis["statistics"] = build_category_statistics(analysis.get("events", []))
    db.update_job(job_id, analysis=analysis)
    return {
        "event": event,
        "audit": audit,
        "attempt_id": audit["attempt_id"],
        "new_candidate_frames": audit["new_candidate_frames"],
        "ocr_attempts": audit["ocr_attempts"],
        "vlm_image_requests": audit["vlm_image_requests"],
        "vlm_text_requests": audit["vlm_text_requests"],
        "vlm_fusion_requests": audit["vlm_fusion_requests"],
        "consensus": {
            "status": event.get("distance_status", "unknown"),
            "frame_ids": event.get("distance_consensus_frame_ids", []),
            "distance_m": event.get("start_distance_m"),
            "confidence": event.get("distance_confidence"),
            "rejection_reasons": audit["rejection_reasons"],
        },
        "candidate_values": sorted({float(reading["distance_m"]) for reading in event.get("distance_readings", []) if reading.get("distance_m") is not None}),
        "trajectory": event.get("distance_trajectory", {}),
        "resolution_level": event.get("distance_resolution_level", "unresolved"),
        "final_distance_m": event.get("location_distance_m"),
        "review_warning": "VLM best-value resolution requires priority operator review." if event.get("distance_resolution_level") == "provisional_vlm_best" else None,
    }


@app.post("/api/jobs/{job_id}/retry-distances")
async def retry_unknown_distances(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] != JobState.REVIEW_REQUIRED:
        raise _api_error(409, "DISTANCE_RETRY_LOCKED", "Distance can only be retried before approval.", {"state": job["state"]})
    analysis = job.get("analysis") or {}
    candidates = [
        event for event in analysis.get("events", [])
        if event.get("distance_status", "unknown") in {"unknown", "conflict"} and event.get("distance_source") != "operator"
    ]
    for event in candidates:
        await _retry_event_distance(job, event)
    analysis["pipe_map"] = build_pipe_map(analysis.get("events", []), analysis.get("frames", []), (analysis.get("video") or {}).get("end_distance_m"))
    analysis["statistics"] = build_category_statistics(analysis.get("events", []))
    updated = db.update_job(job_id, analysis=analysis)
    return {"retried": len(candidates), "job": _public_job(updated)}


@app.patch("/api/jobs/{job_id}/end-distance")
def patch_end_distance(job_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] != JobState.REVIEW_REQUIRED:
        raise HTTPException(409, detail={"code": "REVIEW_LOCKED", "message": "End distance can only be corrected before approval", "details": {"state": job["state"]}})
    try:
        value = float(payload["distance_m"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, detail={"code": "INVALID_END_DISTANCE", "message": "A non-negative distance_m is required", "details": {}}) from exc
    if not 0 <= value <= 1_000_000:
        raise HTTPException(422, detail={"code": "INVALID_END_DISTANCE", "message": "End distance is outside the supported range", "details": {}})
    analysis = job["analysis"] or {}
    video = analysis.setdefault("video", {})
    previous = video.get("end_distance_m")
    audit = video.setdefault("end_distance_audit", [])
    audit.append({"previous_distance_m": previous, "distance_m": value, "operator": str(payload.get("operator") or job.get("metadata", {}).get("operator") or "Local operator"), "changed_at": utc_now(), "source": "operator"})
    video.update({"end_distance_m": value, "end_distance_confidence": 1.0, "end_distance_status": "confirmed", "end_distance_source": "operator"})
    analysis["pipe_map"] = build_pipe_map(analysis.get("events", []), analysis.get("frames", []), value)
    return _public_job(db.update_job(job_id, analysis=analysis))


def _approve_and_export(job: dict[str, Any]) -> dict[str, Any]:
    job_id = job["id"]
    approved = db.update_job(job_id, state=JobState.APPROVED, stage_message="Analysis approved; generating reports", approved_at=utc_now())
    if not approved.get("parameters", {}).get("reporting", {}).get("auto_export", True):
        return {"job": _public_job(approved), "export": {"status": "not_requested", "downloads": {}}}
    try:
        paths = export_all(approved)
        exported = db.update_job(job_id, state=JobState.EXPORTED, stage_message="Analysis approved and report bundle ready")
        return {"job": _public_job(exported), "export": {"status": "ready", "downloads": {kind: f"/api/jobs/{job_id}/exports/{kind}" for kind in paths}}}
    except Exception as exc:
        approved = db.update_job(job_id, state=JobState.APPROVED, stage_message="Analysis approved; report generation needs retry")
        return {"job": _public_job(approved), "export": {"status": "failed", "downloads": {}, "error": f"{type(exc).__name__}: {exc}"}}


@app.post("/api/jobs/{job_id}/approve")
def approve(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] != JobState.REVIEW_REQUIRED:
        raise HTTPException(409, "Job is not awaiting review")
    unreviewed = [item["id"] for item in (job["analysis"] or {}).get("events", []) if not item.get("reviewed")]
    if unreviewed:
        raise HTTPException(409, detail={"code": "UNREVIEWED_EVENTS", "message": "Review all events before approval", "details": {"count": len(unreviewed), "event_ids": unreviewed}})
    return _approve_and_export(job)


@app.post("/api/jobs/{job_id}/accept-ai-review")
def accept_ai_review(job_id: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] != JobState.REVIEW_REQUIRED:
        raise HTTPException(409, detail={"code": "REVIEW_LOCKED", "message": "AI review acceptance is only available before approval", "details": {"state": job["state"]}})
    if payload.get("risk_acknowledged") is not True:
        raise HTTPException(422, detail={"code": "RISK_ACKNOWLEDGEMENT_REQUIRED", "message": "Explicit AI review risk acknowledgement is required", "details": {}})
    analysis = job.get("analysis") or {}
    now = utc_now()
    operator = str(payload.get("operator") or job.get("metadata", {}).get("operator") or "Local operator")
    count = 0
    for event in analysis.get("events", []):
        if not event.get("reviewed"):
            event["reviewed"] = True
            event["review_method"] = "ai_bulk_acceptance"
            event["reviewed_at"] = now
            count += 1
    analysis.setdefault("review_audit", []).append({
        "action": "accept_all_ai_results", "operator": operator, "occurred_at": now,
        "events_accepted": count, "risk_acknowledged": True,
    })
    job = db.update_job(job_id, analysis=analysis, stage_message=f"{count} AI results accepted by operator; generating reports")
    return _approve_and_export(job)


@app.post("/api/jobs/{job_id}/exports")
def create_exports(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] not in {JobState.APPROVED, JobState.EXPORTED}:
        raise HTTPException(409, "Approve the analysis before exporting")
    paths = export_all(job)
    updated = db.update_job(job_id, state=JobState.EXPORTED, stage_message="Report bundle ready")
    return {
        "job": _public_job(updated),
        "downloads": {kind: f"/api/jobs/{job_id}/exports/{kind}" for kind in paths},
    }


@app.get("/api/jobs/{job_id}/exports/bundle")
def download_export_bundle(job_id: str) -> FileResponse:
    job = _get_job(job_id)
    if job["state"] not in {JobState.APPROVED, JobState.EXPORTED}:
        raise _api_error(409, "EXPORT_BUNDLE_LOCKED", "Approve the analysis before downloading its report bundle.", {"state": job["state"]})
    export_dir = settings.exports_dir / job_id
    processing_log = export_dir / "cctv-defect-processing-log.xlsx"
    export_processing_log(
        job, processing_log, activities=db.list_job_activity(job_id),
        stage_metrics=db.list_stage_metrics(job_id), api_activity=_job_api_activity(job),
    )
    sources = [export_dir / f"cctv-defect-report.{kind}" for kind in ("pdf", "xlsx", "json")] + [processing_log]
    missing = [path.name for path in sources if not path.is_file()]
    if missing:
        raise _api_error(404, "EXPORT_FILES_MISSING", "Generate all report files before downloading the bundle.", {"missing": missing})
    manifest = {
        "application": "PipeDefect-VL",
        "application_version": __version__,
        "job_id": job_id,
        "created_at": utc_now(),
        "files": [
            {"name": path.name, "size_bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in sources
        ],
    }
    bundle = export_dir / "cctv-defect-report-bundle.zip"
    temporary = bundle.with_suffix(".zip.tmp")
    with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sources:
            archive.write(path, arcname=path.name)
        archive.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    temporary.replace(bundle)
    return FileResponse(bundle, media_type="application/zip", filename=bundle.name)


@app.get("/api/jobs/{job_id}/exports/processing-log")
def download_processing_log(job_id: str) -> FileResponse:
    job = _get_job(job_id)
    if job["state"] not in {JobState.APPROVED, JobState.EXPORTED}:
        raise _api_error(409, "PROCESSING_LOG_LOCKED", "Approve the analysis before downloading its processing log.", {"state": job["state"]})
    destination = settings.exports_dir / job_id / "cctv-defect-processing-log.xlsx"
    destination.parent.mkdir(parents=True, exist_ok=True)
    export_processing_log(
        job, destination, activities=db.list_job_activity(job_id),
        stage_metrics=db.list_stage_metrics(job_id), api_activity=_job_api_activity(job),
    )
    return FileResponse(
        destination,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=destination.name,
    )


@app.get("/api/jobs/{job_id}/exports/{kind}")
def download_export(job_id: str, kind: str) -> FileResponse:
    if kind not in {"pdf", "xlsx", "json"}:
        raise HTTPException(404, "Unknown export type")
    _get_job(job_id)
    path = settings.exports_dir / job_id / f"cctv-defect-report.{kind}"
    if not path.exists():
        raise HTTPException(404, "Export has not been generated")
    media_type = {"pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "json": "application/json"}[kind]
    return FileResponse(path, media_type=media_type, filename=path.name)


@app.post("/api/jobs/{job_id}/exports/reveal")
def reveal_export_directory(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    if job["state"] not in {JobState.APPROVED, JobState.EXPORTED}:
        raise _api_error(409, "EXPORT_DIRECTORY_LOCKED", "Approve the analysis before opening its report directory.", {"state": job["state"]})
    root = settings.exports_dir.resolve()
    target = (root / job_id).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise _api_error(400, "INVALID_EXPORT_DIRECTORY", "The resolved report directory is outside the application export root.", {}) from exc
    if not target.is_dir():
        raise _api_error(404, "EXPORT_DIRECTORY_NOT_FOUND", "Generate the report files before opening their application directory.", {})
    if not sys.platform.startswith("win"):
        raise _api_error(501, "PLATFORM_NOT_SUPPORTED", "Opening the report directory is supported only on Windows.", {"platform": sys.platform})
    subprocess.Popen(["explorer.exe", str(target)], shell=False)
    return {"opened": True, "directory": str(target)}


@app.get("/api/jobs/{job_id}/video")
def video(job_id: str) -> FileResponse:
    job = _get_job(job_id)
    path = Path(job["source_path"])
    return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "video/mp4")


@app.get("/api/jobs/{job_id}/frames/{frame_id}")
def frame(job_id: str, frame_id: str) -> FileResponse:
    if not frame_id.startswith("frm-") or not frame_id[4:].isdigit():
        raise HTTPException(404, "Invalid frame ID")
    _get_job(job_id)
    path = settings.jobs_dir / job_id / "frames" / f"{frame_id}.jpg"
    if not path.exists():
        raise HTTPException(404, "Frame not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/api/jobs/{job_id}/progress")
async def progress(job_id: str) -> StreamingResponse:
    _get_job(job_id)

    async def events() -> AsyncIterator[str]:
        last_payload = ""
        last_emitted = time.monotonic()
        while True:
            job = _get_job(job_id)
            payload = json.dumps({
                "state": job["state"], "progress": job["progress"],
                "message": job["stage_message"], "error": job["error"],
                "progress_detail": job.get("progress_detail"),
                "updated_at": job.get("updated_at"),
            })
            if payload != last_payload:
                yield f"event: progress\ndata: {payload}\n\n"
                last_payload = payload
                last_emitted = time.monotonic()
            elif time.monotonic() - last_emitted >= 10:
                yield f"event: heartbeat\ndata: {json.dumps({'at': utc_now()})}\n\n"
                last_emitted = time.monotonic()
            if job["state"] in {JobState.REVIEW_REQUIRED, JobState.APPROVED, JobState.EXPORTED, JobState.FAILED, JobState.CANCELLED}:
                break
            await asyncio.sleep(0.5)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

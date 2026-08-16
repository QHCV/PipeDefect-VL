from __future__ import annotations

import asyncio
import json
import subprocess
import threading
import time
import traceback
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np

from .algorithms import (
    FrameResult,
    apply_event_distances,
    build_observations,
    calculate_review_priority,
    group_temporal_events,
    observation_to_dict,
)
from .config import LABELS, settings
from .db import Database
from .inference import ClassifierClient, DistanceVlmClient, InferenceError, MockClassifierClient, deterministic_description
from .job_cleanup import purge_job_artifacts
from .models import JobState
from .pipe_map import build_pipe_map
from .statistics import build_category_statistics
from .runtime_config import runtime_config


class CancelledError(RuntimeError):
    pass


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(path)


def _is_transient_inference_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError)):
        return True
    text = str(exc).lower()
    return isinstance(exc, InferenceError) and any(code in text for code in ("http 502", "http 503", "http 504", "temporarily unavailable"))


def _frame_snapshot(frame: FrameResult) -> dict[str, Any]:
    return {
        "id": frame.id, "index": frame.index, "time_s": frame.time_s,
        "image_path": frame.image_path, "probabilities": frame.probabilities,
        "distance_m": frame.distance_m, "distance_confidence": frame.distance_confidence,
        "sharpness": frame.sharpness, "exposure_quality": frame.exposure_quality,
    }


def _load_preprocessing_checkpoint(path: Path) -> tuple[list[FrameResult], dict[str, Any]] | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        frames = [FrameResult(**item) for item in payload["frames"]]
        if not frames or any(not Path(frame.image_path).is_file() for frame in frames):
            return None
        return frames, payload["video"]
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _frame_quality(image: np.ndarray) -> tuple[float, float]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    mean = float(gray.mean()) / 255
    exposure = max(0.0, 1.0 - abs(mean - 0.5) * 2)
    return sharpness, exposure


def extract_frames(
    video_path: Path, output_dir: Path, sampling_fps: float, preprocessing_workers: int = 4, prefetch_batches: int = 2
) -> tuple[list[FrameResult], dict[str, Any]]:
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError("FFmpeg/OpenCV could not open the uploaded video")
    source_fps = float(capture.get(cv2.CAP_PROP_FPS) or 0)
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    duration = frame_count / source_fps if source_fps > 0 else 0
    if source_fps <= 0 or frame_count <= 0:
        capture.release()
        raise RuntimeError("Video has invalid FPS or frame count metadata")
    output_dir.mkdir(parents=True, exist_ok=True)
    step = max(source_fps / sampling_fps, 1.0)
    next_source_index = 0.0
    results: list[FrameResult] = []
    pending: list[Future[FrameResult]] = []
    submitted = 0
    source_index = 0
    max_pending = max(1, preprocessing_workers * max(prefetch_batches, 1))

    def prepare(image: np.ndarray, sample_index: int, sampled_source_index: int) -> FrameResult:
        frame_id = f"frm-{sample_index:06d}"
        path = output_dir / f"{frame_id}.jpg"
        cv2.imwrite(str(path), image, [cv2.IMWRITE_JPEG_QUALITY, 90])
        sharpness, exposure = _frame_quality(image)
        return FrameResult(
            id=frame_id, index=sample_index, time_s=sampled_source_index / source_fps,
            image_path=str(path), probabilities={label["code"]: 0.0 for label in LABELS},
            sharpness=sharpness, exposure_quality=exposure,
        )

    with ThreadPoolExecutor(max_workers=max(1, preprocessing_workers), thread_name_prefix="frame-prep") as executor:
        while True:
            ok, image = capture.read()
            if not ok:
                break
            if source_index + 1e-6 >= next_source_index:
                pending.append(executor.submit(prepare, image.copy(), submitted, source_index))
                submitted += 1
                next_source_index += step
                if len(pending) >= max_pending:
                    results.append(pending.pop(0).result())
            source_index += 1
        results.extend(future.result() for future in pending)
    capture.release()
    return results, {
        "source_fps": source_fps,
        "frame_count": frame_count,
        "duration_s": duration,
        "width": width,
        "height": height,
        "sampled_frames": len(results),
    }


class PipelineWorker:
    def __init__(self, db: Database):
        self.db = db
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._gpu_sample_at = 0.0
        self._gpu_sample: dict[str, Any] = {}

    def _gpu_metrics(self) -> dict[str, Any]:
        if time.monotonic() - self._gpu_sample_at < 2:
            return self._gpu_sample
        try:
            completed = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                check=True, capture_output=True, text=True, timeout=2,
            )
            utilization, used, total = [float(value.strip()) for value in completed.stdout.splitlines()[0].split(",")]
            self._gpu_sample = {"gpu_utilization_percent": utilization, "gpu_memory_used_mb": used, "gpu_memory_total_mb": total}
        except (OSError, subprocess.SubprocessError, ValueError, IndexError):
            self._gpu_sample = {"gpu_utilization_percent": None, "gpu_memory_used_mb": None, "gpu_memory_total_mb": None}
        self._gpu_sample_at = time.monotonic()
        return self._gpu_sample

    def start(self) -> None:
        self.db.recover_interrupted_jobs()
        self._thread = threading.Thread(target=self._loop, name="pipescope-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _progress(
        self,
        job_id: str,
        *,
        state: str,
        progress: float,
        message: str,
        **detail: Any,
    ) -> None:
        current = self.db.get_job(job_id) or {}
        previous = dict(current.get("progress_detail") or {})
        now_dt = datetime.now(UTC)
        now = now_dt.isoformat()
        started_at = current.get("processing_started_at") or now
        try:
            total_elapsed_s = max(0.0, (now_dt - datetime.fromisoformat(started_at)).total_seconds())
        except (TypeError, ValueError):
            started_at = now
            total_elapsed_s = 0.0
        recent = list(previous.get("recent_activity") or [])
        if not recent or recent[-1].get("message") != message:
            recent.append({"at": now, "stage": state, "message": message})
        stage_started_at = previous.get("stage_started_at") if previous.get("stage") == state else now
        if previous.get("stage") and previous.get("stage") != state and previous.get("stage_started_at"):
            try:
                previous_duration = max(0.0, (now_dt - datetime.fromisoformat(previous["stage_started_at"])).total_seconds())
            except (TypeError, ValueError):
                previous_duration = None
            self.db.update_stage_metric(
                job_id, previous["stage"], previous["stage_started_at"], previous,
                finished_at=now, duration_s=previous_duration,
            )
        try:
            stage_elapsed_s = max(0.0, (now_dt - datetime.fromisoformat(stage_started_at)).total_seconds())
        except (TypeError, ValueError):
            stage_elapsed_s = 0.0
        payload = {
            **previous,
            "stage": state,
            "status": "running",
            "percent": round(max(0.0, min(1.0, progress)) * 100, 1),
            "message": message,
            "stage_started_at": stage_started_at,
            "processing_started_at": started_at,
            "total_elapsed_s": round(total_elapsed_s, 3),
            "stage_elapsed_s": round(stage_elapsed_s, 3),
            "updated_at": now,
            "recent_activity": recent[-8:],
            **self._gpu_metrics(),
            "loaded_model_family": "classifier_lora_score" if state == JobState.CLASSIFYING else ("base_lm_head" if state == JobState.GENERATING else "none"),
            **detail,
        }
        self.db.update_job(
            job_id, state=state, progress=progress, stage_message=message,
            progress_detail=payload,
        )
        self.db.update_stage_metric(job_id, state, stage_started_at, payload)
        if not recent[:-1] or recent[-1].get("message") != recent[-2].get("message"):
            self.db.record_job_activity(job_id, state, str(detail.get("subtask") or ""), "running", message, payload)

    def _loop(self) -> None:
        while not self._stop.is_set():
            job = self.db.claim_next_job()
            if job is None:
                self._stop.wait(0.5)
                continue
            try:
                self._process(job)
            except CancelledError:
                current = self.db.get_job(job["id"])
                if current and current.get("delete_after_cancel"):
                    self.db.delete_job(job["id"])
                    purge_job_artifacts(job["id"])
                elif current:
                    self.db.update_job(job["id"], state=JobState.CANCELLED, progress=1, stage_message="Analysis cancelled")
            except Exception as exc:
                current = self.db.get_job(job["id"]) or job
                service = "classifier" if current.get("state") == JobState.CLASSIFYING else (
                    "distance/report" if current.get("state") == JobState.GENERATING else "pipeline"
                )
                failure_report = {
                    "code": "MODEL_CONNECTION_FAILED" if _is_transient_inference_error(exc) else "ANALYSIS_FAILED",
                    "stage": str(current.get("state", "unknown")),
                    "service": service,
                    "message": str(exc),
                    "exception_type": type(exc).__name__,
                    "recoverable": bool(_is_transient_inference_error(exc) or current.get("state") in {JobState.PREPROCESSING, JobState.CLASSIFYING}),
                    "occurred_at": __import__("datetime").datetime.now(__import__("datetime").UTC).isoformat(),
                    "checkpoint_available": (settings.jobs_dir / job["id"] / "classification-checkpoint.json").is_file(),
                    "suggestions": [
                        "Verify the model service is Ready in Settings and that /health responds.",
                        "Use Retry Analysis; completed classification batches will be reused when the configuration is unchanged.",
                        "If the service stopped because of CUDA OOM, reduce the classification batch size and run a versioned re-analysis.",
                    ],
                    "technical_trace": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-8000:],
                }
                finished_at = datetime.now(UTC)
                try:
                    elapsed_s = max(0.0, (finished_at - datetime.fromisoformat(current.get("processing_started_at"))).total_seconds())
                except (TypeError, ValueError):
                    elapsed_s = 0.0
                self.db.record_job_activity(job["id"], str(current.get("state", "unknown")), "failure", "failed", str(exc), failure_report)
                self.db.update_job(
                    job["id"], state=JobState.FAILED, stage_message="Analysis failed; recovery is available",
                    error=str(exc), failure_report=failure_report,
                    processing_finished_at=finished_at.isoformat(), total_elapsed_s=elapsed_s,
                    progress_detail={
                        **(current.get("progress_detail") or {}), "status": "failed",
                        "message": str(exc), "updated_at": failure_report["occurred_at"],
                    },
                )

    def _check_cancel(self, job_id: str) -> None:
        job = self.db.get_job(job_id)
        if job and job["cancel_requested"]:
            raise CancelledError()

    def _process(self, job: dict[str, Any]) -> None:
        job_id = job["id"]
        parameters = job["parameters"]
        work_dir = settings.jobs_dir / job_id
        frames_dir = work_dir / "frames"
        preprocessing_checkpoint = work_dir / "preprocessing-checkpoint.json"
        classification_checkpoint = work_dir / "classification-checkpoint.json"
        self._progress(job_id, state=JobState.PREPROCESSING, progress=0.04, message="Preparing sampled frames", subtask="video_decode")
        performance = parameters.get("performance", {})
        restored = _load_preprocessing_checkpoint(preprocessing_checkpoint)
        if restored:
            frames, video = restored
            self._progress(job_id, state=JobState.PREPROCESSING, progress=0.14, message=f"Reused {len(frames)} prepared frames", completed_items=len(frames), total_items=len(frames), checkpoint_reused=True)
        else:
            frames, video = extract_frames(
                Path(job["source_path"]), frames_dir, parameters["sampling_fps"],
                int(performance.get("preprocessing_workers", 4)), int(performance.get("prefetch_batches", 2)),
            )
            _write_json_atomic(preprocessing_checkpoint, {"video": video, "frames": [_frame_snapshot(frame) for frame in frames]})
        self._check_cancel(job_id)

        self._progress(job_id, state=JobState.CLASSIFYING, progress=0.15, message="Calling classifier API", subtask="gpu_microbatch", requested_batch=int(performance.get("classifier_batch_size", parameters["batch_size"])))
        classifier_config = runtime_config.service("classifier")
        use_mock = settings.inference_mode == "mock" and not classifier_config.get("url")
        if not classifier_config.get("enabled"):
            raise RuntimeError("Enable the Classifier model in Settings before analysis")
        if not use_mock and not classifier_config["url"]:
            raise RuntimeError("Configure the Classifier API URL in Settings before analysis")
        classifier = MockClassifierClient() if use_mock else ClassifierClient()
        provenance_calls: list[dict[str, Any]] = []

        async def classify_all() -> None:
            batch_size = max(1, int(performance.get("classifier_batch_size", parameters["batch_size"])))
            checkpoint_key = {
                "source_checksum": job["source_checksum"],
                "sampling_fps": parameters["sampling_fps"],
                "prompt_hash": parameters.get("prompt_hashes", {}).get("classifier"),
                "model": classifier_config.get("model"),
                "url": classifier_config.get("url"),
            }
            completed: dict[str, Any] = {}
            if classification_checkpoint.is_file():
                try:
                    saved = json.loads(classification_checkpoint.read_text(encoding="utf-8"))
                    if saved.get("checkpoint_key") == checkpoint_key:
                        completed = saved.get("completed", {})
                except (OSError, ValueError, json.JSONDecodeError):
                    completed = {}
            for frame in frames:
                saved_frame = completed.get(frame.id)
                if saved_frame:
                    frame.probabilities = saved_frame["probabilities"]
                    provenance_calls.append(saved_frame.get("provenance") or {})
            classification_started = time.perf_counter()
            for offset in range(0, len(frames), batch_size):
                batch = frames[offset : offset + batch_size]
                pending_batch = [frame for frame in batch if frame.id not in completed]
                if not pending_batch:
                    continue
                started = time.perf_counter()
                outputs = None
                max_attempts = int(performance.get("connection_retry_attempts", 4))
                for attempt in range(1, max_attempts + 1):
                    try:
                        outputs = await classifier.classify_many([Path(frame.image_path) for frame in pending_batch], None, bool(performance.get("automatic_oom_backoff", True))) if isinstance(classifier, ClassifierClient) else await asyncio.gather(*(classifier.classify(Path(frame.image_path)) for frame in pending_batch))
                        break
                    except Exception as exc:
                        transient = _is_transient_inference_error(exc)
                        status = "warning" if transient and attempt < max_attempts else "error"
                        self.db.record_api_activity("classifier", f"classify_retry[{attempt}/{max_attempts}]", status, round((time.perf_counter() - started) * 1000), str(exc))
                        if not transient or attempt >= max_attempts:
                            raise
                        delay = min(2 ** (attempt - 1), 8)
                        self.db.update_job(job_id, stage_message=f"Classifier connection interrupted; retrying in {delay}s ({attempt}/{max_attempts})")
                        await asyncio.sleep(delay)
                assert outputs is not None
                self.db.record_api_activity("classifier", f"classify_batch[{len(pending_batch)}]", "success", round((time.perf_counter() - started) * 1000))
                for frame, (probabilities, provenance) in zip(pending_batch, outputs, strict=True):
                    frame.probabilities = probabilities
                    provenance_calls.append(provenance)
                    completed[frame.id] = {"probabilities": probabilities, "provenance": provenance}
                _write_json_atomic(classification_checkpoint, {"checkpoint_key": checkpoint_key, "completed": completed})
                progress = 0.15 + 0.5 * min(1.0, (offset + len(batch)) / max(len(frames), 1))
                completed_count = len(completed)
                elapsed = max(time.perf_counter() - classification_started, 0.001)
                throughput = max(completed_count, 1) / elapsed
                eta = max(len(frames) - completed_count, 0) / max(throughput, 0.001)
                latest_provenance = outputs[-1][1] if outputs else {}
                self._progress(
                    job_id, state=JobState.CLASSIFYING, progress=progress,
                    message=f"Classified {completed_count} of {len(frames)} frames",
                    subtask="gpu_microbatch", completed_items=completed_count, total_items=len(frames),
                    throughput_per_s=round(throughput, 2), eta_s=round(eta, 1),
                    requested_batch=batch_size, actual_batch=int(latest_provenance.get("actual_batch") or len(pending_batch)),
                    oom_backoff_count=int(latest_provenance.get("oom_backoff_count") or 0),
                    last_checkpoint_at=__import__("datetime").datetime.now(__import__("datetime").UTC).isoformat(),
                )
                self._check_cancel(job_id)

        asyncio.run(classify_all())
        self._progress(job_id, state=JobState.MERGING, progress=0.68, message="Confirming time-domain observations", subtask="temporal_confirmation")
        observations, temporal_rejections = build_observations(frames, parameters)
        events = group_temporal_events(observations, frames, parameters)

        self._progress(job_id, state=JobState.GENERATING, progress=0.76, message="Positioning event distances", subtask="ocr_then_vlm", total_items=len(events))
        distance_client = DistanceVlmClient()
        distance_config = runtime_config.service("distance")
        frame_by_id = {frame.id: frame for frame in frames}
        distance_readings: list[dict[str, Any]] = []

        async def enrich_events() -> None:
            readings_by_frame: dict[str, dict[str, Any]] = {}
            if parameters["distance_vlm"].get("enabled") and distance_config.get("enabled"):
                end_count = int(parameters["distance_vlm"].get("end_anchor_frames", 3))
                requested_ids = list(dict.fromkeys(
                    [frame_id for event in events for frame_id in event["distance_frame_ids"]]
                    + [frame.id for frame in frames[-end_count:]]
                ))
                distance_batch_size = max(1, int(performance.get("distance_batch_size", 4)))
                for offset in range(0, len(requested_ids), distance_batch_size):
                    frame_ids = requested_ids[offset:offset + distance_batch_size]
                    started = time.perf_counter()
                    batch_readings = await distance_client.read_many([Path(frame_by_id[frame_id].image_path) for frame_id in frame_ids], parameters)
                    status = "success" if any(item.get("accepted") for item in batch_readings) else "warning"
                    self.db.record_api_activity("distance", f"read_distance_batch[{len(frame_ids)}]", status, round((time.perf_counter() - started) * 1000), "; ".join(sorted({str(item.get("reason")) for item in batch_readings if item.get("reason")})))
                    for frame_id, reading in zip(frame_ids, batch_readings, strict=True):
                        frame = frame_by_id[frame_id]
                        normalized = {**reading, "frame_id": frame.id, "time_s": frame.time_s}
                        readings_by_frame[frame_id] = normalized
                        if reading.get("accepted"):
                            frame.distance_m = float(reading["distance_m"])
                            frame.distance_confidence = float(reading["confidence"])

                end_ids = [frame.id for frame in frames[-end_count:] if frame.id in readings_by_frame]
                end_readings = [{**readings_by_frame[frame_id], "anchor": "video_end"} for frame_id in end_ids]
                anchor: dict[str, Any] = {}
                apply_event_distances(
                    anchor, end_readings,
                    min_consensus_frames=int(parameters["distance_vlm"].get("min_consensus_frames", 2)),
                    tolerance_m=float(parameters["distance_vlm"].get("consensus_tolerance_m", 0.2)),
                    single_engine_consensus_frames=int(parameters["distance_vlm"].get("single_engine_consensus_frames", 3)),
                    max_crawler_speed_mps=float(parameters["distance_vlm"].get("max_crawler_speed_mps", 3.0)),
                )
                video.update({
                    "end_distance_m": anchor.get("end_distance_m"),
                    "end_distance_confidence": anchor.get("distance_confidence"),
                    "end_distance_status": anchor.get("distance_status", "unknown"),
                    "end_distance_source": "vision_consensus" if anchor.get("end_distance_m") is not None else "unavailable",
                    "end_distance_readings": end_readings,
                })
                distance_readings.extend(end_readings)
            else:
                video.update({"end_distance_m": None, "end_distance_confidence": None, "end_distance_status": "unknown", "end_distance_source": "unavailable", "end_distance_readings": []})

            for index, event in enumerate(events):
                readings = [{**readings_by_frame[frame_id], "event_id": event["id"]} for frame_id in event["distance_frame_ids"] if frame_id in readings_by_frame]
                distance_readings.extend(readings)
                apply_event_distances(
                    event, readings,
                    min_consensus_frames=int(parameters["distance_vlm"].get("min_consensus_frames", 2)),
                    tolerance_m=float(parameters["distance_vlm"].get("consensus_tolerance_m", 0.2)),
                    single_engine_consensus_frames=int(parameters["distance_vlm"].get("single_engine_consensus_frames", 3)),
                    max_crawler_speed_mps=float(parameters["distance_vlm"].get("max_crawler_speed_mps", 3.0)),
                )
                end_distance = video.get("end_distance_m")
                if end_distance is not None and any(
                    value is not None and float(value) > float(end_distance) + float(parameters["distance_vlm"].get("consensus_tolerance_m", 0.2))
                    for value in (event.get("start_distance_m"), event.get("end_distance_m"))
                ):
                    event["distance_status"] = "conflict"
                    event["start_distance_m"] = None
                    event["end_distance_m"] = None
                event.update(deterministic_description(event))
                event.pop("description_fallback", None)
                calculate_review_priority(event, parameters)
                self._progress(
                    job_id, state=JobState.GENERATING,
                    progress=0.76 + 0.09 * ((index + 1) / max(len(events), 1)),
                    message=f"Positioned {index + 1} of {len(events)} confirmed events",
                    subtask="distance_consensus", completed_items=index + 1, total_items=len(events),
                    ocr_attempts=sum(1 for reading in distance_readings for attempt in reading.get("attempt_log", []) if attempt.get("engine") == "ocr"),
                    vlm_requests=sum(1 for reading in distance_readings for attempt in reading.get("attempt_log", []) if str(attempt.get("engine", "")).startswith("vlm")),
                )
                self._check_cancel(job_id)

        asyncio.run(enrich_events())
        classifier_provenance = provenance_calls[-1] if provenance_calls else {"model": "unknown"}
        analysis = {
            "schema_version": "2.0",
            "video": video,
            "frames": [
                {
                    "id": frame.id,
                    "index": frame.index,
                    "time_s": frame.time_s,
                    "image_url": f"/api/jobs/{job_id}/frames/{frame.id}",
                    "probabilities": frame.probabilities,
                    "distance_m": frame.distance_m,
                    "distance_confidence": frame.distance_confidence,
                    "sharpness": frame.sharpness,
                    "exposure_quality": frame.exposure_quality,
                }
                for frame in frames
            ],
            "distance_readings": distance_readings,
            "observations": [observation_to_dict(item) for item in observations],
            "temporal_rejections": temporal_rejections,
            "events": events,
            "warnings": [
                warning
                for warning in (
                    "Development classifier fallback is active; results are not for production." if use_mock else None,
                    "Distance VLM is not configured; event positions remain unknown."
                    if parameters["distance_vlm"].get("enabled") and not distance_config["url"] else None,
                    "Distance model is disabled; event positions remain unknown."
                    if parameters["distance_vlm"].get("enabled") and not distance_config.get("enabled") else None,
                    "Detection thresholds are not calibrated." if not parameters.get("thresholds_calibrated") else None,
                    "Temporal profiles are engineering defaults and require validation on held-out CCTV data.",
                )
                if warning
            ],
        }
        analysis["pipe_map"] = build_pipe_map(
            analysis["events"], analysis["frames"], analysis["video"].get("end_distance_m")
        )
        analysis["statistics"] = build_category_statistics(analysis["events"])
        provenance = {
            **job["provenance"],
            "classifier": classifier_provenance,
            "description_source": "deterministic_label_template_v1",
            "distance_model": distance_config["model"],
            "distance_api_url": distance_config["url"],
            "inference_mode": settings.inference_mode,
        }
        (work_dir / "analysis.json").write_text(json.dumps(analysis, indent=2), encoding="utf-8")
        current_progress = (self.db.get_job(job_id) or {}).get("progress_detail") or {}
        final_now = datetime.now(UTC)
        if current_progress.get("stage") and current_progress.get("stage_started_at"):
            try:
                stage_duration = max(0.0, (final_now - datetime.fromisoformat(current_progress["stage_started_at"])).total_seconds())
            except (TypeError, ValueError):
                stage_duration = None
            self.db.update_stage_metric(job_id, current_progress["stage"], current_progress["stage_started_at"], current_progress, finished_at=final_now.isoformat(), duration_s=stage_duration)
        self.db.update_job(
            job_id,
            state=JobState.REVIEW_REQUIRED,
            progress=1,
            stage_message="Review required",
            progress_detail={
                **((self.db.get_job(job_id) or {}).get("progress_detail") or {}),
                "stage": JobState.REVIEW_REQUIRED,
                "status": "complete",
                "percent": 100.0,
                "message": "Analysis complete; operator review required",
                "completed_items": len(events),
                "total_items": len(events),
                "updated_at": __import__("datetime").datetime.now(__import__("datetime").UTC).isoformat(),
            },
            analysis=analysis,
            provenance=provenance,
            failure_report=None,
            error=None,
            processing_finished_at=(finished_at := final_now).isoformat(),
            total_elapsed_s=max(0.0, (finished_at - datetime.fromisoformat((self.db.get_job(job_id) or {}).get("processing_started_at") or finished_at.isoformat())).total_seconds()),
        )
        self.db.record_job_activity(job_id, JobState.REVIEW_REQUIRED, "complete", "complete", "Analysis complete; operator review required", {"event_count": len(events)})

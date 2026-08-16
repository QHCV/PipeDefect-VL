from fastapi.testclient import TestClient
from pathlib import Path
from types import SimpleNamespace
import json
import zipfile

import app.main as main_module
from app.db import Database
from app.main import app
from app.runtime_config import RuntimeConfig


def test_health_declares_v108_runtime_contract() -> None:
    with TestClient(app) as client:
        payload = client.get("/api/health").json()
    assert payload["app_version"] == "1.0.8"
    assert payload["api_contract_version"] == 7
    assert "exact_classifier_contract" in payload["features"]
    assert "gpu_ppocr_v6" in payload["features"]
    assert payload["api_contract_version"] >= 3
    assert {"distance_retry", "export_reveal", "export_bundle"} <= set(payload["features"])
    assert {"multimodal_distance_fusion", "trajectory_distance_resolution", "engineering_log_export", "pipe_map_scene_v2", "server_elapsed_time"} <= set(payload["features"])
    assert {"deterministic_event_descriptions", "normal_event_disposition", "category_statistics", "scrollable_job_activity"} <= set(payload["features"])
    assert payload["instance_id"]


def test_api_connection_endpoint_has_safe_contract(monkeypatch) -> None:
    async def fake_test_connection(self, image_path):
        return {
            "ok": True,
            "service": "distance",
            "message": "Distance API contract is valid.",
            "latency_ms": 1,
            "model": "test-model",
            "details": {"detected": True},
        }

    monkeypatch.setattr(main_module.DistanceVlmClient, "test_connection", fake_test_connection)
    with TestClient(app) as client:
        response = client.post("/api/system/test-api/distance")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {"ok", "service", "message", "latency_ms", "model", "details"}
    assert payload["service"] == "distance"
    assert "token" not in str(payload).lower()


def test_api_connection_rejects_unknown_service() -> None:
    with TestClient(app) as client:
        response = client.post("/api/system/test-api/unknown")
    assert response.status_code == 404


def test_ai_bulk_acceptance_requires_risk_and_creates_audit(tmp_path: Path, monkeypatch) -> None:
    database = Database(tmp_path / "jobs.db")
    database.initialize()
    database.create_job({
        "id": "review-job", "name": "Review", "state": "review_required", "source_filename": "test.mp4",
        "source_path": str(tmp_path / "test.mp4"), "source_checksum": "abc", "metadata": {"operator": "QH"},
        "parameters": {"reporting": {"auto_export": False}}, "provenance": {},
    })
    database.update_job("review-job", analysis={"events": [{"id": "evt-1", "reviewed": False}]})
    monkeypatch.setattr(main_module, "db", database)
    try:
        main_module.accept_ai_review("review-job", {"risk_acknowledged": False})
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 422
    else:
        raise AssertionError("Bulk acceptance succeeded without explicit risk acknowledgement")
    result = main_module.accept_ai_review("review-job", {"risk_acknowledged": True, "operator": "QH"})
    assert result["job"]["analysis"]["events"][0]["review_method"] == "ai_bulk_acceptance"
    assert result["job"]["analysis"]["review_audit"][0]["risk_acknowledged"] is True


def test_reveal_exports_uses_validated_windows_directory_without_shell(tmp_path: Path, monkeypatch) -> None:
    export_root = tmp_path / "exports"
    target = export_root / "job-1"
    target.mkdir(parents=True)
    calls = []
    monkeypatch.setattr(main_module, "settings", SimpleNamespace(exports_dir=export_root))
    monkeypatch.setattr(main_module, "_get_job", lambda job_id: {"id": job_id, "state": "exported"})
    monkeypatch.setattr(main_module.sys, "platform", "win32")
    monkeypatch.setattr(main_module.subprocess, "Popen", lambda args, shell=False: calls.append((args, shell)))
    result = main_module.reveal_export_directory("job-1")
    assert result["opened"] is True
    assert calls == [(["explorer.exe", str(target.resolve())], False)]


def test_export_bundle_contains_all_formats_and_sha256_manifest(tmp_path: Path, monkeypatch) -> None:
    export_root = tmp_path / "exports"
    target = export_root / "job-zip"
    target.mkdir(parents=True)
    for kind in ("pdf", "xlsx", "json"):
        (target / f"cctv-defect-report.{kind}").write_bytes(f"test-{kind}".encode())
    monkeypatch.setattr(main_module, "settings", SimpleNamespace(exports_dir=export_root))
    monkeypatch.setattr(main_module, "_get_job", lambda job_id: {"id": job_id, "state": "exported"})
    response = main_module.download_export_bundle("job-zip")
    bundle = Path(response.path)
    with zipfile.ZipFile(bundle) as archive:
        assert set(archive.namelist()) == {"cctv-defect-report.pdf", "cctv-defect-report.xlsx", "cctv-defect-report.json", "cctv-defect-processing-log.xlsx", "manifest.json"}
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["application_version"] == "1.0.8"
    assert all(len(item["sha256"]) == 64 for item in manifest["files"])


def test_analysis_defaults_are_locked_while_job_is_active(tmp_path: Path, monkeypatch) -> None:
    database = Database(tmp_path / "jobs.db")
    database.initialize()
    database.create_job({
        "id": "active-job", "name": "Active", "state": "classifying", "source_filename": "test.mp4",
        "source_path": str(tmp_path / "test.mp4"), "source_checksum": "abc", "metadata": {},
        "parameters": {}, "provenance": {},
    })
    config = RuntimeConfig(tmp_path / "runtime.json")
    monkeypatch.setattr(main_module, "db", database)
    monkeypatch.setattr(main_module, "runtime_config", config)
    payload = config.read()
    payload["analysis_parameters"]["sampling_fps"] = 3.0
    try:
        main_module.update_runtime_settings(payload)
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 409
        assert exc.detail["code"] == "ANALYSIS_SETTINGS_LOCKED"
        assert exc.detail["details"]["active_job_ids"] == ["active-job"]
    else:
        raise AssertionError("Analysis defaults changed while an analysis job was active")


def test_job_timing_and_activity_are_durable(tmp_path: Path) -> None:
    database = Database(tmp_path / "audit.db")
    database.initialize()
    database.create_job({
        "id": "timed", "name": "Timed", "state": "uploaded", "source_filename": "test.mp4",
        "source_path": str(tmp_path / "test.mp4"), "source_checksum": "abc", "metadata": {},
        "parameters": {}, "provenance": {},
    })
    claimed = database.claim_next_job()
    assert claimed and claimed["processing_started_at"]
    database.record_job_activity("timed", "preprocessing", "decode", "running", "Decoded frame", {"completed": 1})
    database.update_stage_metric("timed", "preprocessing", claimed["processing_started_at"], {"completed": 1})
    assert database.list_job_activity("timed")[0]["detail"]["completed"] == 1
    assert database.list_stage_metrics("timed")[0]["stage"] == "preprocessing"


def test_job_activity_paging_is_newest_first_and_cursor_safe(tmp_path: Path, monkeypatch) -> None:
    database = Database(tmp_path / "activity.db")
    database.initialize()
    database.create_job({
        "id": "activity", "name": "Activity", "state": "review_required", "source_filename": "test.mp4",
        "source_path": str(tmp_path / "test.mp4"), "source_checksum": "abc", "metadata": {},
        "parameters": {}, "provenance": {},
    })
    for index in range(5):
        database.record_job_activity("activity", "generating", "distance", "running", f"Positioned {index}")
    first = database.page_job_activity("activity", limit=2)
    assert first["total"] == 5
    assert [item["message"] for item in first["items"]] == ["Positioned 4", "Positioned 3"]
    second = database.page_job_activity("activity", limit=2, before_id=first["next_before_id"])
    assert [item["message"] for item in second["items"]] == ["Positioned 2", "Positioned 1"]


def test_normal_disposition_is_audited_and_rebuilds_statistics(tmp_path: Path, monkeypatch) -> None:
    database = Database(tmp_path / "review.db")
    database.initialize()
    database.create_job({
        "id": "normal-job", "name": "Review", "state": "review_required", "source_filename": "test.mp4",
        "source_path": str(tmp_path / "test.mp4"), "source_checksum": "abc", "metadata": {"operator": "QH"},
        "parameters": {}, "provenance": {},
    })
    database.update_job("normal-job", analysis={"video": {}, "frames": [], "events": [{
        "id": "evt-1", "label_code": "PL", "label_name": "Pipe Fracture / Crack", "category": "structural",
        "peak_probability": .8, "start_time_s": 1, "end_time_s": 2, "reviewed": False,
    }]})
    monkeypatch.setattr(main_module, "db", database)
    result = main_module.patch_event("normal-job", "evt-1", main_module.EventPatch(disposition="normal", disposition_reason="No visible crack"))
    assert result["disposition"] == "normal"
    assert result["reviewed"] is True
    assert result["model_label_code"] == "PL"
    assert result["disposition_audit"][-1]["operator"] == "QH"
    refreshed = database.get_job("normal-job")["analysis"]
    assert refreshed["statistics"]["effective_event_count"] == 0
    assert refreshed["statistics"]["excluded_normal_count"] == 1

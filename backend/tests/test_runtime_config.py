from pathlib import Path

from app.db import Database
from app.runtime_config import DEFAULT_PROMPTS, RuntimeConfig


def test_runtime_settings_redact_and_preserve_tokens(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    saved = store.update({"services": {"report": {"url": "http://localhost:9000", "model": "report-model", "token": "secret"}}})
    assert saved["services"]["report"]["token_configured"] is True
    assert "secret" not in str(saved)

    store.update({"services": {"report": {"url": "http://localhost:9001", "model": "report-model"}}})
    assert store.service("report")["token"] == "secret"


def test_runtime_settings_reject_non_http_url(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    try:
        store.update({"services": {"distance": {"url": "file:///private", "model": "vision"}}})
    except ValueError as exc:
        assert "http:// or https://" in str(exc)
    else:
        raise AssertionError("Unsafe URL scheme was accepted")


def test_runtime_settings_persist_model_control_and_appearance(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    saved = store.update({
        "services": {
            "classifier": {
                "enabled": True,
                "provider": "native",
                "base_model_path": "C:/models/Qwen3.5-2B",
                "adapter_path": "C:/models/checkpoint-8460",
            }
        },
        "appearance": {"theme": "light", "accent": "teal", "language": "zh", "reduce_motion": True},
    })
    assert saved["services"]["classifier"]["enabled"] is True
    assert saved["services"]["classifier"]["base_model_path"].endswith("Qwen3.5-2B")
    assert saved["appearance"] == {"theme": "light", "accent": "teal", "reduce_motion": True, "language": "zh", "font_scale": 1.0}


def test_analysis_defaults_are_validated_and_revisioned(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    current = store.read()
    parameters = current["analysis_parameters"]
    parameters["sampling_fps"] = 3.5
    parameters["batch_size"] = 6
    parameters["distance_vlm"]["attempts_per_frame"] = 3
    saved = store.update({"analysis_parameters": parameters})
    assert saved["analysis_parameters"]["sampling_fps"] == 3.5
    assert saved["performance"]["classifier_batch_size"] == 6
    assert saved["config_revision"] == 2


def test_enabled_classes_and_unified_temporal_mode_are_validated(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    parameters = store.read()["analysis_parameters"]
    parameters["enabled_classes"] = ["AJ", "PL"]
    parameters["temporal_mode"] = "unified"
    parameters["unified_temporal_profile"]["min_positive_hits"] = 4
    saved = store.update({"analysis_parameters": parameters})
    assert saved["analysis_parameters"]["enabled_classes"] == ["AJ", "PL"]
    assert saved["analysis_parameters"]["temporal_mode"] == "unified"
    assert saved["analysis_parameters"]["unified_temporal_profile"]["min_positive_hits"] == 4


def test_parameter_usage_assigns_selective_and_temporal_settings_to_real_consumers() -> None:
    from app.parameter_usage import build_parameter_usage

    usage = {item["path"]: item["stage"] for item in build_parameter_usage({
        "enabled_classes": ["AJ", "PL"],
        "temporal_mode": "unified",
        "unified_temporal_profile": {"min_positive_hits": 3},
        "class_temporal_profiles": {"AJ": "localized"},
        "representative_min_separation_s": 1.0,
    })}
    assert usage["enabled_classes"] == "classification_filter"
    assert usage["temporal_mode"] == "temporal_confirmation"
    assert usage["unified_temporal_profile.min_positive_hits"] == "temporal_confirmation"
    assert usage["class_temporal_profiles.AJ"] == "temporal_confirmation"
    assert usage["representative_min_separation_s"] == "representative_frame_selection"


def test_self_test_prompts_are_editable_but_contract_checked(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    saved = store.update({"self_test_prompts": {"distance": "Inspect the fixture and return only XX.XX m or UNKNOWN."}})
    assert saved["self_test_prompts"]["distance"].startswith("Inspect")
    try:
        store.update({"self_test_prompts": {"distance": "Guess a number"}})
    except ValueError as exc:
        assert "20 to 1000" in str(exc) or "required contract terms" in str(exc)
    else:
        raise AssertionError("Unsafe self-test prompt was accepted")


def test_prompt_and_performance_revision_are_validated_and_snapshotted(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    before = store.public()["config_revision"]
    saved = store.update({"performance": {"distance_batch_size": 8}, "prompts": {"distance": "Read only the visible crawler distance."}})
    assert saved["config_revision"] == before + 1
    snapshot = store.analysis_defaults()
    assert snapshot["performance"]["distance_batch_size"] == 8
    assert snapshot["prompts"]["distance"].startswith("Read only")
    assert len(snapshot["prompt_hashes"]["distance"]) == 64


def test_prompt_reset_creates_revision(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    changed = store.update({"prompts": {"distance": "Read the visible crawler distance only."}})
    reset = store.reset_prompts(["distance"])
    assert reset["config_revision"] == changed["config_revision"] + 1
    assert reset["prompts"]["distance"] == DEFAULT_PROMPTS["distance"]
    assert "XX.XX m" in reset["prompt_protocols"]["distance"]


def test_v108_new_job_snapshot_excludes_description_only_settings(tmp_path: Path) -> None:
    snapshot = RuntimeConfig(tmp_path / "settings.json").analysis_defaults()
    assert "generation" not in snapshot
    assert "report_batch_size" not in snapshot["performance"]
    assert set(snapshot["prompts"]) == {"classifier", "distance"}
    assert set(snapshot["prompt_protocols"]) == {"classifier", "distance"}
    assert "agent" not in snapshot["reporting"]


def test_editable_protocol_preserves_required_contract(tmp_path: Path) -> None:
    store = RuntimeConfig(tmp_path / "settings.json")
    protocol = store.public()["prompt_protocols"]["distance"] + " Always preserve the decimal point."
    saved = store.update({"prompt_protocols": {"distance": protocol}})
    assert saved["prompt_protocols"]["distance"].endswith("decimal point.")
    try:
        store.update({"prompt_protocols": {"distance": "Return a distance if one appears."}})
    except ValueError as exc:
        assert "missing required terms" in str(exc) or "40 to 4000" in str(exc)
    else:
        raise AssertionError("Unsafe distance protocol was accepted")


def test_database_records_api_activity(tmp_path: Path) -> None:
    database = Database(tmp_path / "jobs.db")
    database.initialize()
    database.record_api_activity("classifier", "test_api", "success", 42, "valid response")
    activity = database.list_api_activity()
    assert activity[0]["service"] == "classifier"
    assert activity[0]["latency_ms"] == 42
    assert activity[0]["status"] == "success"


def test_database_deletes_only_requested_job(tmp_path: Path) -> None:
    database = Database(tmp_path / "jobs.db")
    database.initialize()
    database.create_job({
        "id": "job-1", "name": "Test", "state": "review_required", "source_filename": "test.mp4",
        "source_path": str(tmp_path / "test.mp4"), "source_checksum": "abc", "metadata": {},
        "parameters": {}, "provenance": {},
    })
    assert database.delete_job("job-1") is True
    assert database.get_job("job-1") is None
    assert database.delete_job("job-1") is False


def test_database_persists_structured_failure_report(tmp_path: Path) -> None:
    database = Database(tmp_path / "jobs.db")
    database.initialize()
    database.create_job({
        "id": "job-failed", "name": "Test", "state": "uploaded", "source_filename": "test.mp4",
        "source_path": str(tmp_path / "test.mp4"), "source_checksum": "abc", "metadata": {},
        "parameters": {}, "provenance": {},
    })
    report = {"code": "MODEL_CONNECTION_FAILED", "recoverable": True}
    database.update_job("job-failed", state="failed", failure_report=report, error="connection failed")
    assert database.get_job("job-failed")["failure_report"] == report

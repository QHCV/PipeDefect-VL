from __future__ import annotations

from typing import Any


STAGE_BY_PREFIX = {
    "sampling_fps": "frame_sampling",
    "batch_size": "classification",
    "global_threshold": "classification",
    "enabled_classes": "classification_filter",
    "class_thresholds": "classification",
    "thresholds_calibrated": "classification",
    "exit_delta": "temporal_confirmation",
    "high_confidence_gate": "temporal_confirmation",
    "temporal": "temporal_confirmation",
    "temporal_mode": "temporal_confirmation",
    "temporal_profiles": "temporal_confirmation",
    "class_temporal_profiles": "temporal_confirmation",
    "unified_temporal_profile": "temporal_confirmation",
    "representative_frames": "representative_frame_selection",
    "representative_min_separation_s": "representative_frame_selection",
    "distance_vlm": "distance_extraction",
    "performance": "runtime_scheduler",
    "reporting": "export",
    "review_experience": "review",
    "prompts": "model_requests",
    "prompt_protocols": "model_requests",
    "prompt_hashes": "provenance",
    "classifier_contract_hash": "classification",
    "config_revision": "provenance",
}


def build_parameter_usage(parameters: dict[str, Any]) -> list[dict[str, Any]]:
    """Create an auditable list of every effective setting and its consumer."""
    usage: list[dict[str, Any]] = []

    def visit(path: str, value: Any) -> None:
        if isinstance(value, dict):
            for key in sorted(value):
                visit(f"{path}.{key}" if path else key, value[key])
            return
        prefix = path.split(".", 1)[0]
        usage.append({"path": path, "stage": STAGE_BY_PREFIX.get(prefix, "pipeline"), "value": value})

    visit("", parameters)
    return usage

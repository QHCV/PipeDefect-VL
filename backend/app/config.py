from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path(os.getenv("PIPESCOPE_DATA_DIR", ROOT / "data"))
    base_model_dir: Path = Path(os.getenv("PIPESCOPE_BASE_MODEL", ROOT / "models" / "Qwen3.5-2B"))
    classifier_root: Path = Path(
        os.getenv("PIPESCOPE_CLASSIFIER_ROOT", ROOT / "models" / "WZPipe_cls")
    )
    inference_mode: str = os.getenv("PIPESCOPE_INFERENCE_MODE", "api")
    classifier_api_url: str = os.getenv("PIPESCOPE_CLASSIFIER_API_URL", "")
    classifier_api_token: str = os.getenv("PIPESCOPE_CLASSIFIER_API_TOKEN", "")
    classifier_model: str = os.getenv("PIPESCOPE_CLASSIFIER_MODEL", "Qwen3.5-2B-LoRA-classifier")
    report_api_url: str = os.getenv("PIPESCOPE_REPORT_API_URL", "")
    report_api_token: str = os.getenv("PIPESCOPE_REPORT_API_TOKEN", "")
    report_model: str = os.getenv("PIPESCOPE_REPORT_MODEL", "Qwen3.5-2B")
    distance_api_url: str = os.getenv("PIPESCOPE_DISTANCE_API_URL", os.getenv("PIPESCOPE_REPORT_API_URL", ""))
    distance_api_token: str = os.getenv("PIPESCOPE_DISTANCE_API_TOKEN", os.getenv("PIPESCOPE_REPORT_API_TOKEN", ""))
    distance_model: str = os.getenv("PIPESCOPE_DISTANCE_MODEL", os.getenv("PIPESCOPE_REPORT_MODEL", "Qwen3.5-2B"))
    api_timeout_s: float = float(os.getenv("PIPESCOPE_API_TIMEOUT_S", "120"))
    ocr_worker_api_url: str = os.getenv("PIPEDEFECT_OCR_API_URL", "http://127.0.0.1:8002")
    cors_origins: tuple[str, ...] = tuple(
        x.strip()
        for x in os.getenv("PIPESCOPE_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
        if x.strip()
    )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "pipescope.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.uploads_dir, self.jobs_dir, self.exports_dir):
            path.mkdir(parents=True, exist_ok=True)


settings = Settings()


LABELS: list[dict[str, Any]] = [
    {"id": 0, "code": "AJ", "name": "Lateral Branch Connection", "category": "structural", "description": "A regular or semi-regular lateral branch interface in the main pipe wall; exclude holes, cracks, and penetrating objects."},
    {"id": 1, "code": "BJ", "name": "Deformed Pipe (Ovality)", "category": "functional", "description": "Overall pipe cross-section is visibly oval or out of round."},
    {"id": 2, "code": "BX", "name": "Pipe Deformation by Compression", "category": "structural", "description": "Local indentation, flattening, narrowing, or abnormal shape caused by external compression."},
    {"id": 3, "code": "CJ", "name": "Siltation / Sediment Deposits", "category": "functional", "description": "Mud, silt, or sediment accumulated mainly along the pipe invert or another low area."},
    {"id": 4, "code": "CK", "name": "Joint Misalignment (Lateral)", "category": "structural", "description": "Adjacent pipe sections are offset vertically or laterally, producing an uneven joint step."},
    {"id": 5, "code": "CQ", "name": "Test Sealant Residue", "category": "functional", "description": "Gel-like, block-like, or ring-shaped sealing material remaining after testing or repair."},
    {"id": 6, "code": "CR", "name": "Foreign Object Penetrating Pipe", "category": "structural", "description": "An external object visibly penetrates through the pipe wall into the bore."},
    {"id": 7, "code": "FS", "name": "Pipe Wall Corrosion / Spalling", "category": "structural", "description": "Roughness, pitting, material loss, flaking, or corrosion is visible on the wall."},
    {"id": 8, "code": "FZ", "name": "Surface Debris / FOG Accumulation", "category": "functional", "description": "Floating or adhered debris, grease, oil, or FOG accumulation on the internal surface."},
    {"id": 9, "code": "JG", "name": "Pipe Wall Deposits", "category": "functional", "description": "Scale, deposits, or adhered layers distributed mainly across the pipe wall."},
    {"id": 10, "code": "PL", "name": "Pipe Fracture / Crack", "category": "structural", "description": "Linear cracking, fracture lines, splits, or broken gaps in the pipe wall."},
    {"id": 11, "code": "QF", "name": "Joint Misalignment (Longitudinal)", "category": "structural", "description": "Adjacent pipe sections are separated or offset along the pipe axis rather than laterally."},
    {"id": 12, "code": "SG", "name": "Root Intrusion", "category": "functional", "description": "Roots or fine fibrous plant material enter through a joint, crack, or wall defect."},
    {"id": 13, "code": "SL", "name": "Infiltration", "category": "structural", "description": "External liquid visibly enters through a joint, crack, or wall defect."},
    {"id": 14, "code": "TJ", "name": "Joint Disconnection", "category": "structural", "description": "Adjacent pipe sections are clearly disconnected with a substantial circumferential gap."},
    {"id": 15, "code": "TL", "name": "Joint Material Ingress", "category": "functional", "description": "A gasket, mortar, seal, or other joint material protrudes into the pipe bore."},
    {"id": 16, "code": "ZW", "name": "Internal Obstruction", "category": "functional", "description": "An internal object or blockage visibly restricts flow or the camera view."},
]

LABEL_BY_CODE = {item["code"]: item for item in LABELS}


DEFAULT_PARAMETERS: dict[str, Any] = {
    "sampling_fps": 2.0,
    "batch_size": 4,
    "global_threshold": 0.5,
    "enabled_classes": [item["code"] for item in LABELS],
    "class_thresholds": {item["code"]: 0.5 for item in LABELS},
    "thresholds_calibrated": False,
    "exit_delta": 0.1,
    "high_confidence_gate": 0.85,
    "temporal_profiles": {
        "localized": {
            "entry_window_s": 1.5,
            "min_positive_hits": 2,
            "min_event_duration_s": 0.35,
            "min_hit_ratio": 0.35,
            "release_gap_s": 0.75,
            "merge_gap_s": 1.0,
        },
        "persistent": {
            "entry_window_s": 2.5,
            "min_positive_hits": 3,
            "min_event_duration_s": 0.75,
            "min_hit_ratio": 0.50,
            "release_gap_s": 1.25,
            "merge_gap_s": 1.75,
        },
        "intermittent": {
            "entry_window_s": 2.5,
            "min_positive_hits": 2,
            "min_event_duration_s": 0.40,
            "min_hit_ratio": 0.30,
            "release_gap_s": 1.50,
            "merge_gap_s": 2.0,
        },
    },
    "class_temporal_profiles": {
        "AJ": "localized", "BJ": "persistent", "BX": "persistent", "CJ": "persistent",
        "CK": "localized", "CQ": "localized", "CR": "localized", "FS": "persistent",
        "FZ": "persistent", "JG": "persistent", "PL": "intermittent", "QF": "localized",
        "SG": "intermittent", "SL": "intermittent", "TJ": "localized", "TL": "localized",
        "ZW": "persistent",
    },
    "temporal_mode": "class_profiles",
    "unified_temporal_profile": {
        "entry_window_s": 2.0,
        "min_positive_hits": 2,
        "min_event_duration_s": 0.5,
        "min_hit_ratio": 0.4,
        "release_gap_s": 1.0,
        "merge_gap_s": 1.5,
    },
    "representative_frames": 3,
    "representative_min_separation_s": 1.0,
    "distance_vlm": {
        "enabled": True,
        "mode": "hybrid",
        "ocr_enabled": True,
        "profile": "meters",
        "custom_regex": "",
        "min_confidence": 0.60,
        "ocr_min_confidence": 0.70,
        "vlm_min_confidence": 0.60,
        "cross_engine_tolerance_m": 0.10,
        "max_frames_per_event": 3,
        "min_consensus_frames": 2,
        "consensus_tolerance_m": 0.20,
        "end_anchor_frames": 5,
        "attempts_per_frame": 3,
        "additional_candidate_frames": 2,
        "retry_unknown": True,
        "ocr_device": "gpu:0",
        "ocr_model": "PP-OCRv6_medium",
        "ocr_batch_size": 4,
        "ocr_timeout_s": 120.0,
        "cpu_fallback": True,
        "single_engine_consensus_frames": 3,
        "max_crawler_speed_mps": 3.0,
        "image_variants": ["original", "subtitle_roi", "clahe", "sharpen_upscale"],
    },
}


def clone_default_parameters() -> dict[str, Any]:
    return json.loads(json.dumps(DEFAULT_PARAMETERS))

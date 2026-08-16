from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class JobState(StrEnum):
    UPLOADED = "uploaded"
    PREPROCESSING = "preprocessing"
    CLASSIFYING = "classifying"
    MERGING = "merging"
    GENERATING = "generating"
    REVIEW_REQUIRED = "review_required"
    APPROVED = "approved"
    EXPORTED = "exported"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STATES = {JobState.REVIEW_REQUIRED, JobState.APPROVED, JobState.EXPORTED, JobState.FAILED, JobState.CANCELLED}


class JobCreateMetadata(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    project: str = Field(default="", max_length=160)
    pipe_id: str = Field(default="", max_length=120)
    start_asset: str = Field(default="", max_length=120)
    end_asset: str = Field(default="", max_length=120)
    inspection_date: str = ""
    operator: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=2000)


class EventPatch(BaseModel):
    label_code: str | None = None
    start_time_s: float | None = Field(default=None, ge=0)
    end_time_s: float | None = Field(default=None, ge=0)
    start_distance_m: float | None = None
    end_distance_m: float | None = None
    notes: str | None = Field(default=None, max_length=4000)
    reviewed: bool | None = None
    representative_frame_ids: list[str] | None = None
    disposition: Literal["defect", "normal"] | None = None
    disposition_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("label_code")
    @classmethod
    def normalize_code(cls, value: str | None) -> str | None:
        return value.upper() if value else value


class TemporalProfile(BaseModel):
    entry_window_s: float = Field(gt=0, le=30)
    min_positive_hits: int = Field(ge=2, le=20)
    min_event_duration_s: float = Field(ge=0, le=30)
    min_hit_ratio: float = Field(gt=0, le=1)
    release_gap_s: float = Field(gt=0, le=30)
    merge_gap_s: float = Field(ge=0, le=60)


class DistanceVlmParameters(BaseModel):
    enabled: bool = True
    mode: str = "hybrid"
    ocr_enabled: bool = True
    profile: str = "meters"
    custom_regex: str = ""
    min_confidence: float = Field(ge=0, le=1)
    ocr_min_confidence: float = Field(default=0.70, ge=0, le=1)
    vlm_min_confidence: float = Field(default=0.60, ge=0, le=1)
    cross_engine_tolerance_m: float = Field(default=0.10, gt=0, le=5)
    max_frames_per_event: int = Field(ge=1, le=6)
    min_consensus_frames: int = Field(default=2, ge=1, le=6)
    consensus_tolerance_m: float = Field(default=0.2, gt=0, le=5)
    end_anchor_frames: int = Field(default=5, ge=1, le=10)
    attempts_per_frame: int = Field(default=3, ge=1, le=3)
    additional_candidate_frames: int = Field(default=2, ge=0, le=5)
    retry_unknown: bool = True
    ocr_device: str = "gpu:0"
    ocr_model: str = "PP-OCRv6_medium"
    ocr_batch_size: int = Field(default=4, ge=1, le=16)
    ocr_timeout_s: float = Field(default=120.0, ge=10, le=600)
    cpu_fallback: bool = True
    single_engine_consensus_frames: int = Field(default=3, ge=2, le=6)
    max_crawler_speed_mps: float = Field(default=3.0, gt=0, le=20)
    image_variants: list[str] = Field(default_factory=lambda: ["original", "subtitle_roi", "clahe", "sharpen_upscale"])

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, value: str) -> str:
        if value not in {"hybrid", "vlm", "ocr"}:
            raise ValueError("Distance mode must be hybrid, vlm, or ocr")
        return value

    @field_validator("ocr_device")
    @classmethod
    def validate_ocr_device(cls, value: str) -> str:
        if value not in {"gpu:0", "cpu"}:
            raise ValueError("OCR device must be gpu:0 or cpu")
        return value


class JobParameters(BaseModel):
    sampling_fps: float = Field(ge=0.5, le=10)
    batch_size: int = Field(ge=1, le=16)
    global_threshold: float = Field(ge=0, le=1)
    enabled_classes: list[str]
    class_thresholds: dict[str, float]
    thresholds_calibrated: bool = False
    exit_delta: float = Field(ge=0, le=0.5)
    high_confidence_gate: float = Field(ge=0, le=1)
    temporal_profiles: dict[str, TemporalProfile]
    class_temporal_profiles: dict[str, str]
    temporal_mode: str = "class_profiles"
    unified_temporal_profile: TemporalProfile
    representative_frames: int = Field(ge=1, le=6)
    representative_min_separation_s: float = Field(ge=0, le=30)
    distance_vlm: DistanceVlmParameters
    config_revision: int = Field(default=1, ge=1)
    performance: dict[str, Any] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)
    prompt_protocols: dict[str, str] = Field(default_factory=dict)
    prompt_hashes: dict[str, str] = Field(default_factory=dict)
    reporting: dict[str, Any] = Field(default_factory=dict)
    review_experience: dict[str, Any] = Field(default_factory=dict)
    classifier_contract_hash: str = ""

    @field_validator("class_temporal_profiles")
    @classmethod
    def validate_profile_assignments(cls, value: dict[str, str], info: Any) -> dict[str, str]:
        profiles = info.data.get("temporal_profiles", {})
        unknown = sorted({profile for profile in value.values() if profile not in profiles})
        if unknown:
            raise ValueError(f"Unknown temporal profiles: {', '.join(unknown)}")
        return value

    @field_validator("enabled_classes")
    @classmethod
    def validate_enabled_classes(cls, value: list[str]) -> list[str]:
        canonical = ("AJ", "BJ", "BX", "CJ", "CK", "CQ", "CR", "FS", "FZ", "JG", "PL", "QF", "SG", "SL", "TJ", "TL", "ZW")
        unknown = sorted(set(value) - set(canonical))
        if unknown:
            raise ValueError(f"Unknown enabled classes: {', '.join(unknown)}")
        if not value:
            raise ValueError("At least one defect class must be enabled")
        if len(set(value)) != len(value):
            raise ValueError("Enabled classes must not contain duplicates")
        return [code for code in canonical if code in value]

    @field_validator("class_thresholds")
    @classmethod
    def validate_class_thresholds(cls, value: dict[str, float]) -> dict[str, float]:
        canonical = {"AJ", "BJ", "BX", "CJ", "CK", "CQ", "CR", "FS", "FZ", "JG", "PL", "QF", "SG", "SL", "TJ", "TL", "ZW"}
        if set(value) != canonical:
            raise ValueError("Class thresholds must contain exactly the canonical 17 defect codes")
        if any(not 0 <= float(threshold) <= 1 for threshold in value.values()):
            raise ValueError("Every class threshold must be between 0 and 1")
        return value

    @field_validator("temporal_mode")
    @classmethod
    def validate_temporal_mode(cls, value: str) -> str:
        if value not in {"class_profiles", "unified"}:
            raise ValueError("Temporal mode must be class_profiles or unified")
        return value

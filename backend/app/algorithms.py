from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import Any, Iterable

from .config import LABELS, LABEL_BY_CODE


@dataclass
class FrameResult:
    id: str
    index: int
    time_s: float
    image_path: str
    probabilities: dict[str, float]
    distance_m: float | None = None
    distance_confidence: float | None = None
    sharpness: float = 0.0
    exposure_quality: float = 0.0


@dataclass
class Observation:
    id: str
    label_code: str
    profile: str
    frame_ids: list[str]
    start_time_s: float
    end_time_s: float
    peak_probability: float
    positive_hits: int
    sampled_frames: int
    hit_ratio: float
    representative_frame_ids: list[str] = field(default_factory=list)


METERS_PATTERNS = (
    re.compile(r"(?:distance|dist|d)?\s*[:=]?\s*(-?\d+(?:[.,]\d+)?)\s*m\b", re.I),
    re.compile(r"\b(-?\d+(?:[.,]\d+)?)\s*(?:meter|metre)s?\b", re.I),
)
CHAINAGE_PATTERN = re.compile(r"\b(?:k\s*)?(\d+)\s*\+\s*(\d+(?:[.,]\d+)?)\b", re.I)


def parse_distance(text: str, profile: str = "meters", custom_regex: str = "") -> float | None:
    normalized = text.replace("O", "0").replace("o", "0")
    if profile == "chainage":
        match = CHAINAGE_PATTERN.search(normalized)
        if match:
            return float(match.group(1)) * 1000 + float(match.group(2).replace(",", "."))
    elif profile == "custom" and custom_regex:
        match = re.search(custom_regex, normalized, re.I)
        if match:
            raw = match.groupdict().get("distance") if match.groupdict() else match.group(1)
            return float(raw.replace(",", "."))
    else:
        for pattern in METERS_PATTERNS:
            match = pattern.search(normalized)
            if match:
                return float(match.group(1).replace(",", "."))
    return None


def _profile_for(code: str, params: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if params.get("temporal_mode", "class_profiles") == "unified":
        return "unified", params["unified_temporal_profile"]
    profile_name = params["class_temporal_profiles"].get(code, "persistent")
    return profile_name, params["temporal_profiles"][profile_name]


def _maximum_hits_in_window(frames: list[FrameResult], code: str, threshold: float, window_s: float) -> int:
    hit_times = [frame.time_s for frame in frames if frame.probabilities.get(code, 0.0) >= threshold]
    left = 0
    best = 0
    for right, value in enumerate(hit_times):
        while value - hit_times[left] > window_s:
            left += 1
        best = max(best, right - left + 1)
    return best


def _time_weighted_hit_ratio(frames: list[FrameResult], code: str, threshold: float, nominal_step_s: float) -> float:
    if len(frames) < 2:
        return 0.0
    support = 0.0
    total = 0.0
    cap = max(nominal_step_s * 1.5, 0.001)
    for index, frame in enumerate(frames):
        if index + 1 < len(frames):
            weight = min(max(frames[index + 1].time_s - frame.time_s, 0.0), cap)
        else:
            weight = min(max(frame.time_s - frames[index - 1].time_s, 0.0), cap)
        total += weight
        if frame.probabilities.get(code, 0.0) >= threshold:
            support += weight
    return support / total if total else 0.0


def build_observations(
    frames: list[FrameResult], params: dict[str, Any]
) -> tuple[list[Observation], list[dict[str, Any]]]:
    """Confirm class observations using timestamps only.

    Distance is deliberately absent from every decision. A one-frame spike can
    never become an observation because every profile requires at least two
    entry-threshold hits inside a bounded time window.
    """
    if not frames:
        return [], []
    ordered = sorted(frames, key=lambda frame: frame.time_s)
    deltas = [b.time_s - a.time_s for a, b in zip(ordered, ordered[1:]) if b.time_s > a.time_s]
    nominal_step_s = statistics.median(deltas) if deltas else 1.0 / max(float(params.get("sampling_fps", 2.0)), 0.1)
    observations: list[Observation] = []
    rejections: list[dict[str, Any]] = []

    enabled_classes = set(params.get("enabled_classes") or [label["code"] for label in LABELS])
    for label in LABELS:
        code = label["code"]
        if code not in enabled_classes:
            continue
        profile_name, profile = _profile_for(code, params)
        entry = float(params["class_thresholds"].get(code, params["global_threshold"]))
        exit_threshold = max(0.0, entry - float(params["exit_delta"]))
        support_frames = [frame for frame in ordered if frame.probabilities.get(code, 0.0) >= exit_threshold]
        clusters: list[list[FrameResult]] = []
        for frame in support_frames:
            if not clusters or frame.time_s - clusters[-1][-1].time_s > float(profile["release_gap_s"]):
                clusters.append([frame])
            else:
                clusters[-1].append(frame)

        for cluster in clusters:
            start_time = cluster[0].time_s
            end_time = cluster[-1].time_s
            interval_frames = [frame for frame in ordered if start_time <= frame.time_s <= end_time]
            entry_hits = [frame for frame in interval_frames if frame.probabilities.get(code, 0.0) >= entry]
            peak = max(frame.probabilities.get(code, 0.0) for frame in cluster)
            duration = end_time - start_time
            hit_ratio = _time_weighted_hit_ratio(interval_frames, code, entry, nominal_step_s)
            max_window_hits = _maximum_hits_in_window(
                interval_frames, code, entry, float(profile["entry_window_s"])
            )
            high_confidence = peak >= float(params["high_confidence_gate"])
            duration_required = float(profile["min_event_duration_s"]) * (0.5 if high_confidence else 1.0)
            ratio_required = float(profile["min_hit_ratio"]) * (0.75 if high_confidence else 1.0)
            reasons: list[str] = []
            if max_window_hits < int(profile["min_positive_hits"]):
                reasons.append("insufficient_repeated_hits")
            if duration < duration_required:
                reasons.append("duration_below_profile_minimum")
            if hit_ratio < ratio_required:
                reasons.append("time_weighted_hit_ratio_too_low")
            if reasons:
                rejections.append(
                    {
                        "label_code": code,
                        "profile": profile_name,
                        "start_time_s": start_time,
                        "end_time_s": end_time,
                        "peak_probability": peak,
                        "positive_hits": len(entry_hits),
                        "hit_ratio": hit_ratio,
                        "reasons": reasons,
                    }
                )
                continue
            observations.append(
                Observation(
                    id=f"obs-{len(observations) + 1:05d}",
                    label_code=code,
                    profile=profile_name,
                    frame_ids=[frame.id for frame in cluster],
                    start_time_s=start_time,
                    end_time_s=end_time,
                    peak_probability=peak,
                    positive_hits=len(entry_hits),
                    sampled_frames=len(interval_frames),
                    hit_ratio=hit_ratio,
                )
            )
    return sorted(observations, key=lambda item: (item.start_time_s, item.label_code)), rejections


def _rank_frames(frames: Iterable[FrameResult], code: str) -> list[FrameResult]:
    def score(frame: FrameResult) -> float:
        probability = frame.probabilities.get(code, 0.0)
        sharpness = min(max(frame.sharpness / 500.0, 0.0), 1.0)
        exposure = min(max(frame.exposure_quality, 0.0), 1.0)
        return 0.72 * probability + 0.18 * sharpness + 0.10 * exposure

    return sorted(frames, key=score, reverse=True)


def _distance_frame_ids(event_frames: list[FrameResult], code: str, limit: int) -> list[str]:
    if not event_frames or limit <= 0:
        return []
    candidates = [
        event_frames[0],
        max(event_frames, key=lambda frame: frame.probabilities.get(code, 0.0)),
        event_frames[-1],
    ]
    result: list[str] = []
    for frame in candidates:
        if frame.id not in result:
            result.append(frame.id)
        if len(result) >= limit:
            break
    for frame in _rank_frames(event_frames, code):
        if frame.id not in result:
            result.append(frame.id)
        if len(result) >= limit:
            break
    return result


def group_temporal_events(
    observations: list[Observation], frames: list[FrameResult], params: dict[str, Any]
) -> list[dict[str, Any]]:
    """Merge only same-class observations using class-profile time gaps."""
    frame_by_id = {frame.id: frame for frame in frames}
    groups: list[list[Observation]] = []
    for observation in sorted(observations, key=lambda item: (item.label_code, item.start_time_s)):
        _, profile = _profile_for(observation.label_code, params)
        if (
            groups
            and groups[-1][0].label_code == observation.label_code
            and observation.start_time_s - groups[-1][-1].end_time_s <= float(profile["merge_gap_s"])
        ):
            groups[-1].append(observation)
        else:
            groups.append([observation])

    events: list[dict[str, Any]] = []
    for group in groups:
        code = group[0].label_code
        event_frames = sorted(
            {frame_by_id[frame_id].id: frame_by_id[frame_id] for item in group for frame_id in item.frame_ids if frame_id in frame_by_id}.values(),
            key=lambda frame: frame.time_s,
        )
        selected: list[FrameResult] = []
        for frame in _rank_frames(event_frames, code):
            if all(abs(frame.time_s - chosen.time_s) >= params["representative_min_separation_s"] for chosen in selected):
                selected.append(frame)
            if len(selected) >= params["representative_frames"]:
                break
        taxonomy = LABEL_BY_CODE[code]
        peak_frame = max(event_frames, key=lambda frame: frame.probabilities.get(code, 0.0)) if event_frames else None
        events.append(
            {
                "id": f"evt-{len(events) + 1:05d}",
                "label_code": code,
                "model_label_code": code,
                "label_name": taxonomy["name"],
                "category": taxonomy["category"],
                "temporal_profile": group[0].profile,
                "start_time_s": min(item.start_time_s for item in group),
                "end_time_s": max(item.end_time_s for item in group),
                "start_distance_m": None,
                "end_distance_m": None,
                "distance_confidence": None,
                "peak_probability": max(item.peak_probability for item in group),
                "peak_frame_id": peak_frame.id if peak_frame else None,
                "peak_time_s": peak_frame.time_s if peak_frame else min(item.start_time_s for item in group),
                "temporal_hit_ratio": min(item.hit_ratio for item in group),
                "temporal_positive_hits": sum(item.positive_hits for item in group),
                "representative_quality": (
                    sum(min(frame.sharpness / 500.0, 1.0) * 0.6 + frame.exposure_quality * 0.4 for frame in selected) / len(selected)
                    if selected else 0.0
                ),
                "observation_ids": [item.id for item in group],
                "representative_frame_ids": [frame.id for frame in selected],
                "distance_frame_ids": _distance_frame_ids(
                    event_frames, code,
                    int(params["distance_vlm"]["max_frames_per_event"])
                    + int(params["distance_vlm"].get("additional_candidate_frames", 0)),
                ),
                "distance_readings": [],
                "description": "",
                "visual_evidence": "",
                "notes": "",
                "reviewed": False,
                "disposition": "defect",
                "disposition_reason": "",
                "disposition_audit": [],
                "review_priority_score": 0,
                "review_priority": "standard",
                "review_reasons": [],
            }
        )
    return sorted(events, key=lambda event: (event["start_time_s"], event["label_code"]))


def apply_event_distances(
    event: dict[str, Any], readings: list[dict[str, Any]], *, min_consensus_frames: int = 2,
    tolerance_m: float = 0.2, single_engine_consensus_frames: int = 3,
    max_crawler_speed_mps: float = 3.0,
) -> None:
    accepted = sorted((item for item in readings if item.get("accepted") and item.get("distance_m") is not None), key=lambda item: item["time_s"])
    event["distance_readings"] = readings
    if event.get("distance_source") == "operator":
        return
    if not accepted:
        event["start_distance_m"] = None
        event["end_distance_m"] = None
        event["distance_confidence"] = None
        event["distance_status"] = "unknown"
        event["location_distance_m"] = None
        event["distance_range_m"] = None
        event["distance_resolution_level"] = "unresolved"
        return

    # Consecutive CCTV frames normally contain different values because the
    # crawler is moving. Validate a time-distance trajectory instead of
    # incorrectly requiring every frame to repeat the same number.
    segments: list[list[dict[str, Any]]] = []
    for reading in accepted:
        if not segments:
            segments.append([reading])
            continue
        previous = segments[-1][-1]
        elapsed = max(float(reading["time_s"]) - float(previous["time_s"]), 0.001)
        speed = abs(float(reading["distance_m"]) - float(previous["distance_m"])) / elapsed
        if speed <= max_crawler_speed_mps:
            segments[-1].append(reading)
        else:
            segments.append([reading])
    target_time = float(event.get("peak_time_s", (float(event.get("start_time_s", 0.0)) + float(event.get("end_time_s", 0.0))) / 2))
    best = max(segments, key=lambda group: (len(group), -min(abs(float(item["time_s"]) - target_time) for item in group)))
    single_engine_only = bool(best) and all(item.get("single_engine") for item in best)
    provisional = any(item.get("resolution_level") == "provisional_vlm_best" for item in best)
    required_frames = max(min_consensus_frames, single_engine_consensus_frames) if single_engine_only else min_consensus_frames
    if len(best) < required_frames and not provisional:
        event["start_distance_m"] = None
        event["end_distance_m"] = None
        event["distance_confidence"] = None
        event["distance_status"] = "conflict"
        event["location_distance_m"] = None
        event["distance_range_m"] = None
        event["distance_resolution_level"] = "unresolved"
        event["distance_trajectory"] = {"status": "insufficient_trajectory_support", "segments": [[item.get("frame_id") for item in group] for group in segments]}
        return
    consensus = sorted(best, key=lambda item: item["time_s"])
    event["start_distance_m"] = float(consensus[0]["distance_m"])
    event["end_distance_m"] = float(consensus[-1]["distance_m"])
    agreement = len(consensus) / max(len(readings), 1)
    event["distance_confidence"] = round(min(float(item["confidence"]) for item in consensus) * agreement, 4)
    event["distance_status"] = "confirmed"
    location = min(consensus, key=lambda item: abs(float(item["time_s"]) - target_time))
    before = max((item for item in consensus if float(item["time_s"]) <= target_time), key=lambda item: float(item["time_s"]), default=None)
    after = min((item for item in consensus if float(item["time_s"]) >= target_time), key=lambda item: float(item["time_s"]), default=None)
    interpolated = False
    if before is not None and after is not None and float(after["time_s"]) > float(before["time_s"]):
        ratio = (target_time - float(before["time_s"])) / (float(after["time_s"]) - float(before["time_s"]))
        event["location_distance_m"] = round(float(before["distance_m"]) + ratio * (float(after["distance_m"]) - float(before["distance_m"])), 4)
        interpolated = target_time not in {float(before["time_s"]), float(after["time_s"])}
    else:
        event["location_distance_m"] = float(location["distance_m"])
    event["distance_range_m"] = [min(float(item["distance_m"]) for item in consensus), max(float(item["distance_m"]) for item in consensus)]
    levels = {str(item.get("resolution_level") or ("verified_vlm" if item.get("single_engine") else "verified_hybrid")) for item in consensus}
    event["distance_resolution_level"] = "provisional_vlm_best" if "provisional_vlm_best" in levels else ("verified_vlm" if single_engine_only else "verified_hybrid")
    event["distance_source"] = "single_engine_consensus" if single_engine_only and not any(item.get("resolution_level") for item in consensus) else event["distance_resolution_level"]
    event["distance_consensus_frame_ids"] = [item.get("frame_id") for item in consensus]
    event["distance_trajectory"] = {
        "status": "accepted", "target_time_s": target_time,
        "max_crawler_speed_mps": max_crawler_speed_mps,
        "frame_ids": event["distance_consensus_frame_ids"],
        "location_interpolated": interpolated,
        "direction": "stationary" if event["distance_range_m"][1] - event["distance_range_m"][0] <= tolerance_m else ("forward" if float(consensus[-1]["distance_m"]) >= float(consensus[0]["distance_m"]) else "reverse"),
    }


def calculate_review_priority(event: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    entry = float(params.get("class_thresholds", {}).get(event["label_code"], params.get("global_threshold", 0.5)))
    margin = abs(float(event.get("peak_probability", 0.0)) - entry)
    probability_score = 30.0 * (1.0 - min(margin / 0.35, 1.0))
    if probability_score >= 15:
        reasons.append("probability_near_threshold")
    temporal_score = 25.0 * (1.0 - min(max(float(event.get("temporal_hit_ratio", 0.0)), 0.0), 1.0))
    if temporal_score >= 12.5:
        reasons.append("limited_temporal_support")
    quality_score = 15.0 * (1.0 - min(max(float(event.get("representative_quality", 0.0)), 0.0), 1.0))
    if quality_score >= 7.5:
        reasons.append("representative_frame_quality")
    distance_status = event.get("distance_status", "unknown")
    provisional_distance = event.get("distance_resolution_level") == "provisional_vlm_best"
    distance_score = 20.0 if distance_status in {"unknown", "conflict"} or provisional_distance else (10.0 if float(event.get("distance_confidence") or 0) < 0.75 else 0.0)
    if distance_score:
        reasons.append("distance_provisional_vlm_best" if provisional_distance else "distance_" + distance_status)
    score = int(round(min(100.0, probability_score + temporal_score + quality_score + distance_score)))
    if provisional_distance:
        score = max(score, 65)
    priority = "high" if score >= 65 else "medium" if score >= 35 else "standard"
    event.update({"review_priority_score": score, "review_priority": priority, "review_reasons": reasons})
    return event


def observation_to_dict(observation: Observation) -> dict[str, Any]:
    return {
        "id": observation.id,
        "label_code": observation.label_code,
        "profile": observation.profile,
        "frame_ids": observation.frame_ids,
        "start_time_s": observation.start_time_s,
        "end_time_s": observation.end_time_s,
        "peak_probability": observation.peak_probability,
        "positive_hits": observation.positive_hits,
        "sampled_frames": observation.sampled_frames,
        "hit_ratio": observation.hit_ratio,
        "representative_frame_ids": observation.representative_frame_ids,
    }

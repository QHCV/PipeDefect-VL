from __future__ import annotations

from app.algorithms import FrameResult, apply_event_distances, build_observations, calculate_review_priority, group_temporal_events, parse_distance
from app.config import clone_default_parameters
from app.inference import _normalize_distance_result, _parse_json_text


def frame(index: int, time_s: float, values: dict[str, float]) -> FrameResult:
    probabilities = {code: 0.0 for code in clone_default_parameters()["class_thresholds"]}
    probabilities.update(values)
    return FrameResult(
        id=f"frm-{index:06d}", index=index, time_s=time_s, image_path="x.jpg",
        probabilities=probabilities, sharpness=200, exposure_quality=0.8,
    )


def test_distance_parsers_normalize_vlm_text() -> None:
    assert parse_distance("Distance: 12.34 m") == 12.34
    assert parse_distance("K0+012.34", "chainage") == 12.34
    assert parse_distance("K2+003.5", "chainage") == 2003.5
    assert parse_distance("D=8,25m") == 8.25
    assert parse_distance("no distance") is None


def test_fenced_vision_json_is_accepted() -> None:
    assert _parse_json_text('```json\n{"raw_text":"12.34 m","confidence":0.99}\n```') == {
        "raw_text": "12.34 m",
        "confidence": 0.99,
    }


def test_distance_parser_accepts_noisy_alias_and_missing_fields() -> None:
    payload = _parse_json_text('Result follows: {"burned-in_crawler_distance":"94.2 m","confidence":0.95} done')
    import json
    normalized = _normalize_distance_result(json.dumps(payload), "decimal_m", "")
    assert normalized["detected"] is True
    assert normalized["distance_m"] == 94.2
    assert normalized["parse_path"] == "alias:burned-in_crawler_distance"
    unknown = _normalize_distance_result('{"confidence":0.8}', "decimal_m", "")
    assert unknown["detected"] is False
    assert unknown["distance_m"] is None
    assert unknown["rejection_reason"] == "missing_distance_field"


def test_single_frame_spike_is_always_rejected() -> None:
    params = clone_default_parameters()
    frames = [frame(0, 0.0, {"PL": 0.99}), frame(1, 0.5, {"PL": 0.05})]
    observations, rejections = build_observations(frames, params)
    assert not [item for item in observations if item.label_code == "PL"]
    rejected = [item for item in rejections if item["label_code"] == "PL"]
    assert rejected and "insufficient_repeated_hits" in rejected[0]["reasons"]


def test_localized_profile_accepts_two_repeated_hits() -> None:
    params = clone_default_parameters()
    frames = [frame(0, 0.0, {"CK": 0.72}), frame(1, 0.5, {"CK": 0.81})]
    observations, _ = build_observations(frames, params)
    ck = [item for item in observations if item.label_code == "CK"]
    assert len(ck) == 1
    assert ck[0].profile == "localized"
    assert ck[0].positive_hits == 2


def test_persistent_profile_requires_three_hits() -> None:
    params = clone_default_parameters()
    two = [frame(0, 0.0, {"BX": 0.8}), frame(1, 1.0, {"BX": 0.85})]
    observations, _ = build_observations(two, params)
    assert not [item for item in observations if item.label_code == "BX"]
    three = two + [frame(2, 2.0, {"BX": 0.82})]
    observations, _ = build_observations(three, params)
    assert len([item for item in observations if item.label_code == "BX"]) == 1


def test_time_weighted_ratio_filters_sparse_false_positive() -> None:
    params = clone_default_parameters()
    frames = [
        frame(0, 0.0, {"BX": 0.8}), frame(1, 0.25, {"BX": 0.0}),
        frame(2, 0.5, {"BX": 0.0}), frame(3, 0.75, {"BX": 0.8}),
        frame(4, 1.0, {"BX": 0.0}), frame(5, 1.25, {"BX": 0.0}),
        frame(6, 1.5, {"BX": 0.8}),
    ]
    observations, rejections = build_observations(frames, params)
    assert not [item for item in observations if item.label_code == "BX"]
    bx = [item for item in rejections if item["label_code"] == "BX"]
    assert "time_weighted_hit_ratio_too_low" in bx[0]["reasons"]


def test_same_class_observations_merge_by_time_without_distance() -> None:
    params = clone_default_parameters()
    frames = [
        frame(0, 0.0, {"PL": 0.8}), frame(1, 0.5, {"PL": 0.85}),
        frame(2, 2.2, {"PL": 0.88}), frame(3, 2.7, {"PL": 0.8}),
    ]
    observations, _ = build_observations(frames, params)
    assert len([item for item in observations if item.label_code == "PL"]) == 2
    events = group_temporal_events(observations, frames, params)
    pl = [event for event in events if event["label_code"] == "PL"]
    assert len(pl) == 1
    assert len(pl[0]["observation_ids"]) == 2
    assert pl[0]["start_distance_m"] is None


def test_simultaneous_classes_remain_independent() -> None:
    params = clone_default_parameters()
    frames = [
        frame(0, 0.0, {"CK": 0.8, "TL": 0.78}),
        frame(1, 0.5, {"CK": 0.82, "TL": 0.81}),
    ]
    observations, _ = build_observations(frames, params)
    events = group_temporal_events(observations, frames, params)
    assert {event["label_code"] for event in events} == {"CK", "TL"}


def test_disabled_class_keeps_probability_but_is_excluded_from_events() -> None:
    params = clone_default_parameters()
    params["enabled_classes"] = ["CK"]
    frames = [frame(0, 0.0, {"CK": 0.8, "TL": 0.99}), frame(1, 0.5, {"CK": 0.82, "TL": 0.99})]
    assert frames[0].probabilities["TL"] == 0.99
    observations, rejections = build_observations(frames, params)
    events = group_temporal_events(observations, frames, params)
    assert {event["label_code"] for event in events} == {"CK"}
    assert not [item for item in rejections if item["label_code"] == "TL"]


def test_unified_temporal_profile_is_used_for_every_enabled_class() -> None:
    params = clone_default_parameters()
    params["enabled_classes"] = ["CK", "BX"]
    params["temporal_mode"] = "unified"
    params["unified_temporal_profile"].update({"min_positive_hits": 2, "min_event_duration_s": 0.4, "min_hit_ratio": 0.3})
    frames = [frame(0, 0.0, {"CK": 0.8, "BX": 0.8}), frame(1, 0.5, {"CK": 0.82, "BX": 0.82})]
    observations, _ = build_observations(frames, params)
    assert {item.label_code for item in observations} == {"CK", "BX"}
    assert {item.profile for item in observations} == {"unified"}


def test_event_distance_uses_only_accepted_vlm_readings() -> None:
    event = {"distance_readings": [], "start_distance_m": None, "end_distance_m": None, "distance_confidence": None}
    readings = [
        {"time_s": 1.0, "distance_m": 4.2, "confidence": 0.9, "accepted": True},
        {"time_s": 2.0, "distance_m": 99.0, "confidence": 0.2, "accepted": False},
        {"time_s": 3.0, "distance_m": 4.3, "confidence": 0.8, "accepted": True},
    ]
    apply_event_distances(event, readings)
    assert event["start_distance_m"] == 4.2
    assert event["end_distance_m"] == 4.3
    assert event["distance_confidence"] == 0.5333
    assert event["distance_status"] == "confirmed"


def test_automatic_distance_retry_never_overwrites_operator_value() -> None:
    event = {
        "distance_readings": [], "start_distance_m": 18.4, "end_distance_m": 18.4,
        "distance_confidence": 1.0, "distance_source": "operator", "distance_status": "confirmed",
    }
    apply_event_distances(event, [{"time_s": 1.0, "distance_m": 99.0, "confidence": 0.99, "accepted": True}])
    assert event["start_distance_m"] == 18.4
    assert event["end_distance_m"] == 18.4
    assert event["distance_source"] == "operator"


def test_single_engine_distance_requires_three_independent_frames() -> None:
    event = {"distance_readings": [], "start_distance_m": None, "end_distance_m": None, "distance_confidence": None}
    readings = [
        {"frame_id": "a", "time_s": 1.0, "distance_m": 8.1, "confidence": 0.9, "accepted": True, "single_engine": True},
        {"frame_id": "b", "time_s": 2.0, "distance_m": 8.2, "confidence": 0.9, "accepted": True, "single_engine": True},
    ]
    apply_event_distances(event, readings)
    assert event["distance_status"] == "conflict"
    readings.append({"frame_id": "c", "time_s": 3.0, "distance_m": 8.15, "confidence": 0.9, "accepted": True, "single_engine": True})
    apply_event_distances(event, readings)
    assert event["distance_status"] == "confirmed"
    assert event["distance_source"] == "single_engine_consensus"


def test_moving_crawler_sequence_forms_trajectory_instead_of_false_conflict() -> None:
    event = {"distance_readings": [], "peak_time_s": 3.0}
    readings = [
        {"frame_id": f"f{index}", "time_s": float(index), "distance_m": value, "confidence": 0.9,
         "accepted": True, "single_engine": False, "resolution_level": "verified_hybrid"}
        for index, value in enumerate([65.5, 65.8, 66.0, 66.5, 66.8], start=1)
    ]
    apply_event_distances(event, readings, max_crawler_speed_mps=3.0)
    assert event["distance_status"] == "confirmed"
    assert event["location_distance_m"] == 66.0
    assert event["distance_range_m"] == [65.5, 66.8]


def test_impossible_speed_jump_is_excluded_from_authoritative_segment() -> None:
    event = {"distance_readings": [], "peak_time_s": 2.0}
    readings = [
        {"frame_id": "a", "time_s": 1.0, "distance_m": 10.0, "confidence": 0.9, "accepted": True},
        {"frame_id": "b", "time_s": 2.0, "distance_m": 10.4, "confidence": 0.9, "accepted": True},
        {"frame_id": "bad", "time_s": 2.1, "distance_m": 80.0, "confidence": 0.9, "accepted": True},
    ]
    apply_event_distances(event, readings, max_crawler_speed_mps=3.0)
    assert event["distance_range_m"] == [10.0, 10.4]
    assert event["location_distance_m"] == 10.4


def test_provisional_vlm_best_is_high_priority_and_auditable() -> None:
    params = clone_default_parameters()
    event = {
        "label_code": "PL", "peak_probability": 0.8, "temporal_hit_ratio": 1.0,
        "representative_quality": 1.0, "description": "Visible linear opening.",
        "distance_status": "confirmed", "distance_confidence": 0.5,
        "distance_resolution_level": "provisional_vlm_best",
    }
    calculate_review_priority(event, params)
    assert event["review_priority"] == "high"
    assert event["review_priority_score"] >= 65
    assert "distance_provisional_vlm_best" in event["review_reasons"]

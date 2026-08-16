from app.pipe_map import build_pipe_map, synchronize_event_label


def event(event_id: str, code: str, distance: float | None, probability: float = 0.7) -> dict:
    return {"id": event_id, "label_code": code, "start_distance_m": distance, "start_time_s": 2.0, "peak_probability": probability}


def test_pipe_map_keeps_labels_separate_from_cluster_count() -> None:
    layout = build_pipe_map([event("a", "CK", 21.2), event("b", "TJ", 21.21, 0.8)], [], 60.0)
    assert layout["clusters"][0]["count"] == 2
    assert layout["clusters"][0]["primary_label_code"] == "TJ"
    assert {item["label_code"] for item in layout["clusters"][0]["items"]} == {"CK", "TJ"}
    assert layout["scene_version"] == 2
    assert layout["pipe"]["open_ends"] is True


def test_pipe_map_uses_authoritative_peak_location() -> None:
    item = event("peak", "PL", 10.0)
    item["location_distance_m"] = 24.5
    layout = build_pipe_map([item], [], 60.0)
    assert layout["clusters"][0]["distance_m"] == 24.5


def test_pipe_map_separates_lanes_unknown_conflict_and_reverse() -> None:
    layout = build_pipe_map(
        [event("struct", "PL", 10), event("functional", "JG", 15), event("unknown", "CK", None), event("outside", "TJ", 70)],
        [{"time_s": 0, "distance_m": 10}, {"time_s": 1, "distance_m": 8}], 60.0,
    )
    assert {cluster["category"] for cluster in layout["clusters"]} == {"structural", "functional"}
    assert layout["unpositioned_event_ids"] == ["unknown"]
    assert layout["conflict_event_ids"] == ["outside"]
    assert layout["reverse_segments"] == [{"from_m": 10.0, "to_m": 8.0}]


def test_label_synchronization_is_authoritative() -> None:
    value = synchronize_event_label({"label_code": "jg", "label_name": "wrong", "category": "structural"})
    assert value["label_code"] == "JG"
    assert value["label_name"] == "Pipe Wall Deposits"
    assert value["category"] == "functional"


def test_normal_disposition_is_excluded_from_pipe_map() -> None:
    normal = event("normal", "PL", 12.0)
    normal["disposition"] = "normal"
    layout = build_pipe_map([normal, event("defect", "JG", 15.0)], [], 60.0)
    assert [item["id"] for cluster in layout["clusters"] for item in cluster["items"]] == ["defect"]

from __future__ import annotations

from typing import Any

from .config import LABEL_BY_CODE


def build_pipe_map(
    events: list[dict[str, Any]],
    frames: list[dict[str, Any]] | None,
    end_distance_m: float | None,
) -> dict[str, Any]:
    """Build the canonical, presentation-neutral pipe-map layout.

    Events remain independent. Clusters only prevent overlapping markers in the
    Web/PDF renderers and never alter event identity or classification data.
    """
    axis_end = float(end_distance_m) if end_distance_m is not None and end_distance_m > 0 else None
    positioned: list[dict[str, Any]] = []
    unpositioned: list[str] = []
    conflicts: list[str] = []
    bucket_width = max((axis_end or 100.0) / 80.0, 0.2)

    for event in events:
        if event.get("disposition", "defect") == "normal":
            continue
        code = str(event.get("label_code", "")).upper()
        label = LABEL_BY_CODE.get(code)
        distance = event.get("location_distance_m", event.get("start_distance_m"))
        if label is None or distance is None or axis_end is None:
            unpositioned.append(str(event.get("id", "")))
            continue
        distance = float(distance)
        if distance < 0 or distance > axis_end:
            conflicts.append(str(event.get("id", "")))
            continue
        positioned.append(
            {
                "id": str(event.get("id", "")),
                "label_code": code,
                "label_name": label["name"],
                "category": label["category"],
                "distance_m": distance,
                "start_time_s": float(event.get("start_time_s", 0.0)),
                "peak_probability": float(event.get("peak_probability", 0.0)),
                "bucket": round(distance / bucket_width),
            }
        )

    grouped: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for item in positioned:
        grouped.setdefault((item["category"], item["bucket"]), []).append(item)

    clusters: list[dict[str, Any]] = []
    for (category, bucket), items in grouped.items():
        ordered = sorted(items, key=lambda value: (-value["peak_probability"], value["start_time_s"], value["id"]))
        primary = ordered[0]
        clusters.append(
            {
                "id": f"{category}-{bucket}",
                "category": category,
                "distance_m": sum(item["distance_m"] for item in items) / len(items),
                "primary_label_code": primary["label_code"],
                "count": len(items),
                "event_ids": [item["id"] for item in ordered],
                "items": ordered,
            }
        )

    reverse_segments: list[dict[str, float]] = []
    ordered_frames = sorted(frames or [], key=lambda frame: float(frame.get("time_s", 0.0)))
    for previous, current in zip(ordered_frames, ordered_frames[1:]):
        start = previous.get("distance_m")
        end = current.get("distance_m")
        if start is None or end is None or axis_end is None:
            continue
        start_value, end_value = float(start), float(end)
        if 0 <= end_value < start_value <= axis_end:
            reverse_segments.append({"from_m": start_value, "to_m": end_value})

    ticks = [0.0] if axis_end is None else [axis_end * index / 10 for index in range(11)]
    return {
        "scene_version": 2,
        "axis_start_m": 0.0,
        "axis_end_m": axis_end,
        "ticks_m": ticks,
        "clusters": sorted(clusters, key=lambda item: (item["distance_m"], item["category"])),
        "unpositioned_event_ids": unpositioned,
        "conflict_event_ids": conflicts,
        "reverse_segments": reverse_segments,
        "pipe": {"open_ends": True, "body_y": 0.5, "body_height": 0.24, "tick_lane": "center"},
        "lanes": {"structural": "above", "functional": "below"},
    }


def synchronize_event_label(event: dict[str, Any]) -> dict[str, Any]:
    code = str(event.get("label_code", "")).upper()
    label = LABEL_BY_CODE.get(code)
    if label is None:
        return event
    event["label_code"] = code
    event["label_name"] = label["name"]
    event["category"] = label["category"]
    return event

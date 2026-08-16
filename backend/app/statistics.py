from __future__ import annotations

from typing import Any

from .config import LABELS


def ensure_event_defaults(event: dict[str, Any]) -> dict[str, Any]:
    """Backfill v1.0.8 review fields without rewriting historical evidence."""
    event.setdefault("disposition", "defect")
    event.setdefault("model_label_code", event.get("label_code"))
    event.setdefault("disposition_reason", "")
    event.setdefault("disposition_audit", [])
    return event


def build_category_statistics(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the single authoritative event-level statistics record."""
    normalized = [ensure_event_defaults(event) for event in events]
    active = [event for event in normalized if event.get("disposition") != "normal"]
    excluded = [event for event in normalized if event.get("disposition") == "normal"]
    total = len(active)
    rows: list[dict[str, Any]] = []
    for label in LABELS:
        matches = [event for event in active if event.get("label_code") == label["code"]]
        probabilities = [float(event.get("peak_probability") or 0.0) for event in matches]
        rows.append(
            {
                "id": label["id"],
                "code": label["code"],
                "name": label["name"],
                "category": label["category"],
                "count": len(matches),
                "share": len(matches) / total if total else 0.0,
                "average_peak_probability": sum(probabilities) / len(probabilities) if probabilities else 0.0,
                "maximum_peak_probability": max(probabilities, default=0.0),
            }
        )
    return {
        "schema_version": 1,
        "effective_event_count": total,
        "structural_event_count": sum(1 for event in active if event.get("category") == "structural"),
        "functional_event_count": sum(1 for event in active if event.get("category") == "functional"),
        "excluded_normal_count": len(excluded),
        "categories": rows,
    }

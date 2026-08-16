from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .config import LABEL_BY_CODE, settings
from .pipe_map import build_pipe_map
from .statistics import build_category_statistics, ensure_event_defaults


def _safe_cell(value: Any) -> Any:
    """Make external text inert in Excel and redact credential-like values."""
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, default=str)
    if isinstance(value, str) and value[:1] in {"=", "+", "-", "@"}:
        return "'" + value
    return value


def _redacted(value: Any, key: str = "") -> Any:
    lowered = key.lower()
    if any(term in lowered for term in ("token", "authorization", "api_key", "secret", "password")):
        return "<redacted>"
    if isinstance(value, dict):
        return {name: _redacted(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [_redacted(item, key) for item in value]
    if isinstance(value, str):
        value = re.sub(r"(?i)Bearer\s+[A-Za-z0-9._~+/-]+", "Bearer <redacted>", value)
        value = re.sub(r"(?i)(api[_ -]?key|token|authorization|password)\s*[:=]\s*\S+", r"\1=<redacted>", value)
    return value


def canonical_report(job: dict[str, Any]) -> dict[str, Any]:
    analysis = job["analysis"] or {}
    events = [ensure_event_defaults(event) for event in analysis.get("events", [])]
    statistics = build_category_statistics(events)
    pipe_map = build_pipe_map(
        events, analysis.get("frames", []),
        (analysis.get("video") or {}).get("end_distance_m"),
    )
    return {
        "schema_version": "1.0",
        "job_id": job["id"],
        "status": job["state"],
        "approved_at": job["approved_at"],
        "source": {
            "filename": job["source_filename"],
            "sha256": job["source_checksum"],
            **(analysis.get("video") or {}),
        },
        "metadata": job["metadata"],
        "parameters": job["parameters"],
        "provenance": job["provenance"],
        "events": events,
        "statistics": statistics,
        "observations": analysis.get("observations", []),
        "frames": analysis.get("frames", []),
        "distance_readings": analysis.get("distance_readings", []),
        "temporal_rejections": analysis.get("temporal_rejections", []),
        "warnings": analysis.get("warnings", []),
        "pipe_map": pipe_map,
        "reporting": job.get("parameters", {}).get("reporting", {}),
        "limitations": [
            "This report does not assign severity or a regulatory condition grade.",
            "Physical positions originate only from accepted vision-language consensus or audited operator values.",
            "All automated events require operator review before approval.",
        ],
    }


def export_json(job: dict[str, Any], destination: Path) -> Path:
    destination.write_text(json.dumps(canonical_report(job), indent=2), encoding="utf-8")
    return destination


def _format_sheet(ws: Any) -> None:
    ws.freeze_panes = "A2"
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="176B87")
        cell.alignment = Alignment(vertical="center")
    for column in ws.columns:
        width = min(55, max(12, max(len(str(cell.value or "")) for cell in column) + 2))
        ws.column_dimensions[column[0].column_letter].width = width


def export_xlsx(job: dict[str, Any], destination: Path) -> Path:
    report = canonical_report(job)
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Field", "Value"])
    active_count = report["statistics"]["effective_event_count"]
    for key, value in {**report["metadata"], "Job ID": report["job_id"], "Source file": report["source"]["filename"], "Approved at": report["approved_at"], "Effective defect count": active_count, "Excluded AI candidates": report["statistics"]["excluded_normal_count"]}.items():
        ws.append([_safe_cell(key), _safe_cell(json.dumps(value) if isinstance(value, (dict, list)) else value)])
    _format_sheet(ws)

    definitions = {
        "Events": report["events"],
        "Category Statistics": report["statistics"]["categories"],
        "Observations": report["observations"],
        "Frame Predictions": report["frames"],
        "Distance Readings": report["distance_readings"],
        "Temporal Rejections": report["temporal_rejections"],
        "Parameters": [{"section": key, "value": json.dumps(value)} for key, value in report["parameters"].items()],
        "Model Provenance": [{"field": key, "value": json.dumps(value)} for key, value in report["provenance"].items()],
    }
    for title, rows in definitions.items():
        sheet = wb.create_sheet(title)
        if not rows:
            sheet.append(["No records"])
            continue
        headers = list(rows[0])
        sheet.append(headers)
        for row in rows:
            sheet.append([_safe_cell(json.dumps(row.get(header), ensure_ascii=False) if isinstance(row.get(header), (dict, list)) else row.get(header)) for header in headers])
        _format_sheet(sheet)
    wb.save(destination)
    return destination


def export_processing_log(
    job: dict[str, Any], destination: Path, *, activities: list[dict[str, Any]],
    stage_metrics: list[dict[str, Any]], api_activity: list[dict[str, Any]],
) -> Path:
    """Create the auditable engineering log without credentials or executable cells."""
    analysis = job.get("analysis") or {}
    wb = Workbook()
    wb.remove(wb.active)

    def add_rows(title: str, headers: list[str], rows: list[list[Any]]) -> None:
        ws = wb.create_sheet(title)
        ws.append(headers)
        for row in rows or [["No records"] + [None] * (len(headers) - 1)]:
            ws.append([_safe_cell(item) for item in row])
        _format_sheet(ws)

    add_rows("Overview", ["Field", "Value"], [
        ["Job ID", job["id"]], ["Name", job.get("name", job["id"])], ["State", job["state"]],
        ["Source file", job.get("source_filename", "")], ["Created at", job.get("created_at")],
        ["Processing started at", job.get("processing_started_at")],
        ["Processing finished at", job.get("processing_finished_at")],
        ["Total elapsed seconds", job.get("total_elapsed_s")],
        ["Effective defect count", build_category_statistics(analysis.get("events", []))["effective_event_count"]],
        ["Excluded AI candidates", build_category_statistics(analysis.get("events", []))["excluded_normal_count"]],
    ])
    add_rows("Stage Timings", ["Stage", "Started at", "Finished at", "Duration s", "Metrics"], [
        [row.get("stage"), row.get("started_at"), row.get("finished_at"), row.get("duration_s"), _redacted(row.get("metrics") or {})]
        for row in stage_metrics
    ])
    add_rows("Parameters", ["Section", "Value"], [
        [key, _redacted(value, key)] for key, value in (job.get("parameters") or {}).items()
    ])
    add_rows("Parameter Usage", ["Path", "Stage", "Value"], [
        [row.get("path"), row.get("stage"), _redacted(row.get("value"), str(row.get("path", "")))]
        for row in (job.get("parameter_usage") or [])
    ])
    add_rows("Model & API Calls", ["Time", "Service", "Operation", "Status", "Latency ms", "Message"], [
        [row.get("created_at"), row.get("service"), row.get("operation"), row.get("status"), row.get("latency_ms"), _redacted(row.get("message"))]
        for row in api_activity
    ])
    distance_attempts: list[list[Any]] = []
    for reading in analysis.get("distance_readings", []):
        attempts = reading.get("attempts") or reading.get("audit") or []
        if isinstance(attempts, dict):
            attempts = [attempts]
        for attempt in attempts:
            distance_attempts.append([
                reading.get("frame_id"), attempt.get("engine"), attempt.get("variant"),
                attempt.get("distance_m"), attempt.get("confidence"), attempt.get("accepted"),
                attempt.get("rejection_reason"), _redacted(attempt.get("raw_text")),
            ])
    add_rows("Distance Attempts", ["Frame", "Engine", "Variant", "Distance m", "Confidence", "Accepted", "Rejection reason", "Raw text"], distance_attempts)
    add_rows("Preliminary Results", ["Event ID", "Code", "Disposition", "Start s", "End s", "Peak", "Location m", "Distance range", "Resolution"], [
        [event.get("id"), event.get("label_code"), event.get("disposition", "defect"), event.get("start_time_s"), event.get("end_time_s"), event.get("peak_probability"),
         event.get("location_distance_m"), event.get("distance_range_m"), event.get("distance_resolution_level")]
        for event in analysis.get("events", [])
    ])
    warning_rows = [["warning", item, None] for item in analysis.get("warnings", [])]
    warning_rows += [[row.get("status"), row.get("message"), row.get("detail")] for row in activities if row.get("status") in {"warning", "failed", "error"}]
    if job.get("error"):
        warning_rows.append(["error", job["error"], _redacted(job.get("failure_report") or {})])
    add_rows("Warnings & Errors", ["Level", "Message", "Detail"], warning_rows)
    add_rows("Activity Timeline", ["Time", "Stage", "Subtask", "Status", "Message", "Detail"], [
        [row.get("created_at"), row.get("stage"), row.get("subtask"), row.get("status"), row.get("message"), _redacted(row.get("detail") or {})]
        for row in activities
    ])
    add_rows("Provenance", ["Field", "Value"], [[key, _redacted(value, key)] for key, value in (job.get("provenance") or {}).items()])
    wb.save(destination)
    return destination


def _pipe_map(layout: dict[str, Any]) -> Drawing:
    width, height = 450, 176
    drawing = Drawing(width, height)
    high = layout.get("axis_end_m")
    pipe_x, pipe_y, pipe_width, pipe_height = 42, 68, width - 64, 44
    drawing.add(Rect(pipe_x, pipe_y, pipe_width, pipe_height, fillColor=colors.HexColor("#DDEBF0"), strokeColor=colors.HexColor("#718FA0"), strokeWidth=1.5))
    drawing.add(Rect(pipe_x + 5, pipe_y + 5, pipe_width - 10, pipe_height - 10, fillColor=colors.HexColor("#F4F9FA"), strokeColor=colors.HexColor("#B8CDD5"), strokeWidth=.7))
    drawing.add(Line(pipe_x + 12, pipe_y + pipe_height / 2, pipe_x + pipe_width - 12, pipe_y + pipe_height / 2, strokeColor=colors.HexColor("#C2D3D9"), strokeWidth=.6))
    if high is None:
        drawing.add(String(width / 2, 12, "Distance unavailable - no accepted OCR/VLM consensus", textAnchor="middle", fontSize=8, fillColor=colors.HexColor("#627D98")))
        return drawing
    high = max(float(high), 1.0)
    x_for = lambda distance: pipe_x + 10 + (float(distance) / high) * (pipe_width - 20)
    drawing.add(String(2, 145, "Structural", fontSize=7, fillColor=colors.HexColor("#486581")))
    drawing.add(String(2, 23, "Functional", fontSize=7, fillColor=colors.HexColor("#486581")))
    for tick in layout.get("ticks_m", []):
        x = x_for(tick)
        drawing.add(Line(x, pipe_y + 8, x, pipe_y + pipe_height - 8, strokeColor=colors.HexColor("#9CB2BC"), strokeWidth=.55))
        drawing.add(String(x, pipe_y + pipe_height / 2 - 2, f"{tick:.1f} m", textAnchor="middle", fontSize=5.8, fillColor=colors.HexColor("#334E5C")))
    for segment in layout.get("reverse_segments", [])[::max(1, len(layout.get("reverse_segments", [])) // 12 or 1)]:
        drawing.add(Line(x_for(segment["from_m"]), pipe_y + 8, x_for(segment["to_m"]), pipe_y + 8, strokeColor=colors.HexColor("#F0A04B"), strokeWidth=1, strokeDashArray=[3, 2]))
    for cluster in layout.get("clusters", []):
        x = x_for(cluster["distance_m"])
        structural = cluster["category"] == "structural"
        y = 148 if structural else 24
        edge = pipe_y + pipe_height if structural else pipe_y
        marker_color = colors.HexColor("#24B8A6" if structural else "#7868E6")
        drawing.add(Line(x, edge, x, y - 7 if structural else y + 7, strokeColor=marker_color, strokeWidth=1))
        drawing.add(Circle(x, y, 8, fillColor=marker_color, strokeColor=colors.white, strokeWidth=1))
        drawing.add(String(x, y - 2.5, cluster["primary_label_code"], textAnchor="middle", fontName="Helvetica-Bold", fontSize=5.8, fillColor=colors.white))
        if cluster["count"] > 1:
            drawing.add(String(x + 8, y + 7, f"×{cluster['count']}", fontName="Helvetica-Bold", fontSize=6, fillColor=colors.HexColor("#243B53")))
    drawing.add(String(width / 2, 54, "PIPE DISTANCE (METRES)", textAnchor="middle", fontName="Helvetica-Bold", fontSize=5.8, fillColor=colors.HexColor("#627D98")))
    return drawing


def export_pdf(job: dict[str, Any], destination: Path) -> Path:
    report = canonical_report(job)
    reporting = report.get("reporting") or {}
    sections = reporting.get("sections") or {}
    enabled = lambda name: bool(sections.get(name, True))
    all_events = report["events"]
    active_events = [event for event in all_events if event.get("disposition", "defect") != "normal"]
    excluded_events = [event for event in all_events if event.get("disposition") == "normal"]
    report_language = reporting.get("language", "en")
    def rendered_description(event: dict[str, Any]) -> str:
        taxonomy = LABEL_BY_CODE[event["label_code"]]
        english = f"{event['label_code']} — {taxonomy['name']} detected as a time-confirmed event. Review the representative frames for authoritative visual evidence."
        chinese = f"{event['label_code']} — {taxonomy['name']} 已被确认为时间域缺陷事件。请以代表帧作为权威视觉证据进行复核。"
        if report_language == "zh":
            return chinese
        if report_language == "bilingual":
            return f"{english}<br/>{chinese}"
        return english
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=22, textColor=colors.HexColor("#102A43"), spaceAfter=8))
    styles.add(ParagraphStyle(name="SmallMuted", parent=styles["BodyText"], fontSize=8, textColor=colors.HexColor("#627D98")))
    styles.add(ParagraphStyle(name="CenterSmall", parent=styles["SmallMuted"], alignment=TA_CENTER))
    doc = SimpleDocTemplate(str(destination), pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=f"{job['name']} — CCTV Defect Report")
    story: list[Any] = [
        Paragraph(str(reporting.get("title") or "CCTV Pipe Defect Analysis"), styles["ReportTitle"]),
        Paragraph(job["name"], styles["Heading2"]),
        Paragraph(f"Job ID: {job['id']} &nbsp;&nbsp; Source: {job['source_filename']}", styles["SmallMuted"]),
        Spacer(1, 6 * mm),
    ]
    if enabled("metadata"):
        metadata_rows = [["Field", "Value"]] + [[str(k).replace("_", " ").title(), str(v or "—")] for k, v in report["metadata"].items()]
        table = Table(metadata_rows, colWidths=[46 * mm, 112 * mm], repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#176B87")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#BCCCDC")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        story.extend([table, Spacer(1, 6 * mm)])
    if enabled("pipe_map"):
        story.extend([Paragraph("Virtual pipe map", styles["Heading2"]), _pipe_map(report["pipe_map"]), Spacer(1, 3 * mm), Paragraph("Structural events are above the pipe; functional events are below it. ×N is a display cluster count, not a defect code.", styles["SmallMuted"]), Spacer(1, 5 * mm)])
    if enabled("warnings") and report.get("warnings"):
        story.extend([Paragraph("Warnings", styles["Heading2"]), *[Paragraph(f"• {item}", styles["BodyText"]) for item in report["warnings"]], Spacer(1, 4 * mm)])
    order = reporting.get("event_order", "review_priority")
    if order == "review_priority":
        active_events = sorted(active_events, key=lambda event: (-int(event.get("review_priority_score", 0)), float(event.get("start_time_s", 0))))
    elif order == "distance":
        active_events = sorted(active_events, key=lambda event: (event.get("start_distance_m") is None, float(event.get("start_distance_m") or 0)))
    elif order == "probability":
        active_events = sorted(active_events, key=lambda event: -float(event.get("peak_probability", 0)))
    elif order == "time":
        active_events = sorted(active_events, key=lambda event: float(event.get("start_time_s", 0)))
    stats = report["statistics"]
    story.append(Paragraph("Defect category statistics", styles["Heading2"]))
    story.append(Paragraph(
        f"Effective defects: {stats['effective_event_count']} | Structural: {stats['structural_event_count']} | Functional: {stats['functional_event_count']} | Operator-excluded candidates: {stats['excluded_normal_count']}",
        styles["BodyText"],
    ))
    nonzero = [row for row in stats["categories"] if row["count"]]
    if nonzero:
        stats_rows = [["Code", "Count", "Share", "Average peak", "Maximum peak"]] + [[row["code"], row["count"], f"{row['share']:.1%}", f"{row['average_peak_probability']:.1%}", f"{row['maximum_peak_probability']:.1%}"] for row in nonzero]
        stats_table = Table(stats_rows, colWidths=[22 * mm, 23 * mm, 28 * mm, 36 * mm, 36 * mm], repeatRows=1)
        stats_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#176B87")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#BCCCDC")), ("ALIGN", (1, 1), (-1, -1), "CENTER")]))
        story.extend([Spacer(1, 2 * mm), stats_table, Spacer(1, 5 * mm)])
    if enabled("event_summary"):
        story.append(Paragraph(f"Detected events: {len(active_events)}", styles["Heading2"]))
        event_rows = [["Code", "Time", "Location", "Evidence level", "Peak", "Reviewed"]]
        for event in active_events:
            distance = "Unknown" if event.get("location_distance_m") is None else f"{event['location_distance_m']:.2f} m"
            event_rows.append([event["label_code"], f"{event['start_time_s']:.1f}–{event['end_time_s']:.1f} s", distance, event.get("distance_resolution_level") or "unresolved", f"{event['peak_probability']:.1%}", "Yes" if event.get("reviewed") else "No"])
        event_table = Table(event_rows, colWidths=[14 * mm, 29 * mm, 28 * mm, 40 * mm, 22 * mm, 24 * mm], repeatRows=1)
        event_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#243B53")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F0F4F8")]), ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#BCCCDC")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        story.extend([event_table, PageBreak()])
    frame_lookup = {frame["id"]: frame for frame in report["frames"]}
    for index, event in enumerate(active_events if enabled("event_details") else [], start=1):
        taxonomy = LABEL_BY_CODE[event["label_code"]]
        story.extend([Paragraph(f"Event {index}: {event['label_code']} — {taxonomy['name']}", styles["Heading2"]), Paragraph(rendered_description(event), styles["BodyText"]), Spacer(1, 2 * mm), Paragraph("Representative frames are the authoritative visual record for operator review.", styles["BodyText"]), Spacer(1, 4 * mm)])
        images: list[Any] = []
        for frame_id in event.get("representative_frame_ids", [])[:int(reporting.get("representative_frames", 3))]:
            if frame_id not in frame_lookup:
                continue
            frame_path = settings.jobs_dir / job["id"] / "frames" / f"{frame_id}.jpg"
            if frame_path.exists():
                images.append(Image(str(frame_path), width=50 * mm, height=32 * mm))
        if images:
            image_table = Table([images], colWidths=[52 * mm] * len(images))
            image_table.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            story.extend([image_table, Spacer(1, 5 * mm)])
        if enabled("operator_notes"):
            story.append(Paragraph(f"Operator notes: {event.get('notes') or 'None'}", styles["SmallMuted"]))
        story.append(Spacer(1, 7 * mm))
    if excluded_events:
        story.extend([PageBreak(), Paragraph("Operator-excluded candidates", styles["Heading2"]), Paragraph("These AI candidates remain in the canonical audit record but are excluded from the formal defect result.", styles["SmallMuted"])])
        excluded_rows = [["Event", "Model label", "Time", "Peak", "Operator reason"]]
        for event in excluded_events:
            excluded_rows.append([
                Paragraph(str(event.get("id") or ""), styles["SmallMuted"]),
                event.get("model_label_code") or event.get("label_code"),
                f"{float(event.get('start_time_s', 0)):.1f}-{float(event.get('end_time_s', 0)):.1f} s",
                f"{float(event.get('peak_probability', 0)):.1%}",
                Paragraph(str(event.get("disposition_reason") or "Not provided"), styles["SmallMuted"]),
            ])
        excluded_table = Table(excluded_rows, colWidths=[28 * mm, 25 * mm, 29 * mm, 20 * mm, 55 * mm], repeatRows=1)
        excluded_table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#526D7A")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), .35, colors.HexColor("#BCCCDC")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.extend([Spacer(1, 3 * mm), excluded_table])
    if enabled("parameters"):
        story.extend([PageBreak(), Paragraph("Analysis parameters", styles["Heading2"]), Paragraph(json.dumps(report["parameters"], indent=2), styles["SmallMuted"])])
    if enabled("model_provenance"):
        story.extend([PageBreak(), Paragraph("Model provenance", styles["Heading2"]), Paragraph(json.dumps(report["provenance"], indent=2), styles["SmallMuted"])])
    if enabled("limitations"):
        story.append(Paragraph("Limitations", styles["Heading2"]))
        for limitation in report["limitations"]:
            story.append(Paragraph(f"• {limitation}", styles["BodyText"]))
    doc.build(story)
    return destination


def export_all(job: dict[str, Any]) -> dict[str, Path]:
    folder = settings.exports_dir / job["id"]
    folder.mkdir(parents=True, exist_ok=True)
    stem = "cctv-defect-report"
    return {
        "json": export_json(job, folder / f"{stem}.json"),
        "xlsx": export_xlsx(job, folder / f"{stem}.xlsx"),
        "pdf": export_pdf(job, folder / f"{stem}.pdf"),
    }

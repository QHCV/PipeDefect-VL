from pathlib import Path

from app.config import clone_default_parameters
from app.exports import canonical_report, export_json, export_pdf, export_processing_log, export_xlsx
from app.statistics import build_category_statistics


def sample_job() -> dict:
    return {
        "id": "test-job",
        "name": "Test inspection",
        "state": "approved",
        "approved_at": "2026-08-10T00:00:00+00:00",
        "source_filename": "test.mp4",
        "source_checksum": "abc",
        "metadata": {"project": "Demo"},
        "parameters": clone_default_parameters(),
        "provenance": {"classifier": {"model": "test"}},
        "analysis": {"video": {"duration_s": 3}, "events": [], "observations": [], "frames": [], "distance_readings": [], "temporal_rejections": [], "warnings": []},
    }


def test_canonical_report_has_no_severity() -> None:
    report = canonical_report(sample_job())
    def keys(value: object) -> set[str]:
        if isinstance(value, dict):
            return {str(key).lower() for key in value} | set().union(*(keys(item) for item in value.values()))
        if isinstance(value, list):
            return set().union(*(keys(item) for item in value), set())
        return set()

    assert "severity" not in keys(report)
    assert report["limitations"]


def test_json_and_xlsx_export(tmp_path: Path) -> None:
    json_path = export_json(sample_job(), tmp_path / "report.json")
    xlsx_path = export_xlsx(sample_job(), tmp_path / "report.xlsx")
    assert json_path.stat().st_size > 100
    assert xlsx_path.stat().st_size > 1000


def test_pdf_export_consumes_report_section_settings(tmp_path: Path) -> None:
    job = sample_job()
    job["parameters"]["reporting"] = {
        "title": "Engineering Review",
        "representative_frames": 2,
        "event_order": "time",
        "sections": {"metadata": False, "pipe_map": True, "event_summary": True, "event_details": False, "operator_notes": False, "parameters": False, "model_provenance": False, "warnings": False, "limitations": True},
    }
    pdf_path = export_pdf(job, tmp_path / "report.pdf")
    assert pdf_path.read_bytes().startswith(b"%PDF")
    assert pdf_path.stat().st_size > 1000


def test_processing_log_has_required_sheets_and_neutralizes_formula_cells(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    job = sample_job()
    job.update({"created_at": "2026-08-11T00:00:00+00:00", "parameter_usage": [], "error": None})
    destination = export_processing_log(
        job, tmp_path / "processing-log.xlsx",
        activities=[{"created_at": "2026-08-11T00:00:01+00:00", "stage": "classifying", "subtask": "batch", "status": "warning", "message": "=HYPERLINK(\"x\")", "detail": {}}],
        stage_metrics=[], api_activity=[{"created_at": "2026-08-11T00:00:01+00:00", "service": "distance", "operation": "fusion", "status": "ok", "latency_ms": 10, "message": "Authorization: Bearer secret-token"}],
    )
    workbook = load_workbook(destination, data_only=False)
    assert workbook.sheetnames == ["Overview", "Stage Timings", "Parameters", "Parameter Usage", "Model & API Calls", "Distance Attempts", "Preliminary Results", "Warnings & Errors", "Activity Timeline", "Provenance"]
    assert workbook["Activity Timeline"]["E2"].value.startswith("'=")
    assert "secret-token" not in workbook["Model & API Calls"]["F2"].value


def test_statistics_and_normal_disposition_share_one_export_source(tmp_path: Path) -> None:
    from openpyxl import load_workbook

    job = sample_job()
    job["analysis"]["events"] = [
        {"id": "a", "label_code": "PL", "label_name": "Pipe Fracture / Crack", "category": "structural", "peak_probability": .8, "start_time_s": 1.0, "end_time_s": 2.0, "disposition": "defect"},
        {"id": "b", "label_code": "PL", "label_name": "Pipe Fracture / Crack", "category": "structural", "peak_probability": .6, "start_time_s": 3.0, "end_time_s": 4.0, "disposition": "normal", "disposition_reason": "No visible crack"},
    ]
    expected = build_category_statistics(job["analysis"]["events"])
    report = canonical_report(job)
    assert report["statistics"] == expected
    assert report["statistics"]["effective_event_count"] == 1
    assert report["statistics"]["excluded_normal_count"] == 1
    workbook = load_workbook(export_xlsx(job, tmp_path / "statistics.xlsx"))
    assert "Category Statistics" in workbook.sheetnames
    pdf_path = export_pdf(job, tmp_path / "statistics.pdf")
    assert pdf_path.read_bytes().startswith(b"%PDF")


def test_distance_stage_has_no_event_description_network_calls() -> None:
    pipeline_source = (Path(__file__).parents[1] / "app" / "pipeline.py").read_text(encoding="utf-8")
    assert "describe_event(" not in pipeline_source
    assert "deterministic_description(event)" in pipeline_source

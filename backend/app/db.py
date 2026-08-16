from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class Database:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    state TEXT NOT NULL,
                    progress REAL NOT NULL DEFAULT 0,
                    stage_message TEXT NOT NULL DEFAULT '',
                    source_filename TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    source_checksum TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    parameters_json TEXT NOT NULL,
                    analysis_json TEXT,
                    provenance_json TEXT NOT NULL,
                    error TEXT,
                    failure_report_json TEXT,
                    progress_detail_json TEXT,
                    parameter_usage_json TEXT,
                    cancel_requested INTEGER NOT NULL DEFAULT 0,
                    delete_after_cancel INTEGER NOT NULL DEFAULT 0,
                    deletion_requested_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    approved_at TEXT,
                    processing_started_at TEXT,
                    processing_finished_at TEXT,
                    total_elapsed_s REAL
                );
                CREATE INDEX IF NOT EXISTS idx_jobs_state_created ON jobs(state, created_at);
                CREATE TABLE IF NOT EXISTS api_activity (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    status TEXT NOT NULL,
                    latency_ms INTEGER,
                    message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_api_activity_created ON api_activity(created_at DESC);
                CREATE TABLE IF NOT EXISTS job_activity (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    subtask TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_job_activity_job_created ON job_activity(job_id, created_at);
                CREATE TABLE IF NOT EXISTS stage_metrics (
                    job_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    duration_s REAL,
                    metrics_json TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY(job_id, stage),
                    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS job_revisions (
                    job_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    parameters_json TEXT NOT NULL,
                    analysis_json TEXT,
                    provenance_json TEXT NOT NULL,
                    artifacts_path TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY(job_id, revision),
                    FOREIGN KEY(job_id) REFERENCES jobs(id) ON DELETE CASCADE
                );
                """
            )
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            if "failure_report_json" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN failure_report_json TEXT")
            if "progress_detail_json" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN progress_detail_json TEXT")
            if "delete_after_cancel" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN delete_after_cancel INTEGER NOT NULL DEFAULT 0")
            if "deletion_requested_at" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN deletion_requested_at TEXT")
            if "parameter_usage_json" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN parameter_usage_json TEXT")
            if "processing_started_at" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN processing_started_at TEXT")
            if "processing_finished_at" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN processing_finished_at TEXT")
            if "total_elapsed_s" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN total_elapsed_s REAL")
            conn.execute(
                "UPDATE jobs SET delete_after_cancel=1, deletion_requested_at=COALESCE(deletion_requested_at, updated_at) "
                "WHERE cancel_requested=1 AND state='uploaded'"
            )

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        result = dict(row)
        for key in ("metadata_json", "parameters_json", "analysis_json", "provenance_json", "failure_report_json", "progress_detail_json", "parameter_usage_json"):
            raw = result.pop(key, None)
            result[key.removesuffix("_json")] = json.loads(raw) if raw else None
        result["cancel_requested"] = bool(result["cancel_requested"])
        result["delete_after_cancel"] = bool(result.get("delete_after_cancel"))
        return result

    def create_job(self, job: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self.connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id,name,state,progress,stage_message,source_filename,source_path,source_checksum,
                    metadata_json,parameters_json,provenance_json,parameter_usage_json,created_at,updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    job["id"], job["name"], job["state"], 0, "Waiting for analysis",
                    job["source_filename"], job["source_path"], job["source_checksum"],
                    json.dumps(job["metadata"]), json.dumps(job["parameters"]),
                    json.dumps(job["provenance"]), json.dumps(job.get("parameter_usage") or []), now, now,
                ),
            )
        return self.get_job(job["id"])

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            return self._decode(conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())

    def list_jobs(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [self._decode(row) for row in rows]

    def delete_job(self, job_id: str) -> bool:
        with self._lock, self.connect() as conn:
            cursor = conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
            return cursor.rowcount == 1

    def record_api_activity(self, service: str, operation: str, status: str, latency_ms: int | None, message: str = "") -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                "INSERT INTO api_activity(service,operation,status,latency_ms,message,created_at) VALUES(?,?,?,?,?,?)",
                (service, operation, status, latency_ms, message[:500], utc_now()),
            )
            conn.execute("DELETE FROM api_activity WHERE id NOT IN (SELECT id FROM api_activity ORDER BY id DESC LIMIT 1000)")

    def list_api_activity(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id,service,operation,status,latency_ms,message,created_at FROM api_activity ORDER BY id DESC LIMIT ?",
                (min(max(limit, 1), 200),),
            ).fetchall()
        return [dict(row) for row in rows]

    def record_job_activity(self, job_id: str, stage: str, subtask: str, status: str, message: str, detail: dict[str, Any] | None = None) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                "INSERT INTO job_activity(job_id,stage,subtask,status,message,detail_json,created_at) VALUES(?,?,?,?,?,?,?)",
                (job_id, stage, subtask, status, message[:1000], json.dumps(detail or {}), utc_now()),
            )

    def list_job_activity(self, job_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT stage,subtask,status,message,detail_json,created_at FROM job_activity WHERE job_id=? ORDER BY id", (job_id,)).fetchall()
        return [{"stage": row["stage"], "subtask": row["subtask"], "status": row["status"], "message": row["message"], "created_at": row["created_at"], "detail": json.loads(row["detail_json"] or "{}")} for row in rows]

    def page_job_activity(self, job_id: str, *, limit: int = 200, before_id: int | None = None) -> dict[str, Any]:
        page_size = min(max(int(limit), 1), 200)
        with self.connect() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM job_activity WHERE job_id=?", (job_id,)).fetchone()[0])
            if before_id is None:
                rows = conn.execute(
                    "SELECT id,stage,subtask,status,message,created_at FROM job_activity WHERE job_id=? ORDER BY id DESC LIMIT ?",
                    (job_id, page_size),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id,stage,subtask,status,message,created_at FROM job_activity WHERE job_id=? AND id<? ORDER BY id DESC LIMIT ?",
                    (job_id, before_id, page_size),
                ).fetchall()
        items = [dict(row) for row in rows]
        return {"items": items, "total": total, "next_before_id": items[-1]["id"] if len(items) == page_size else None}

    def list_stage_metrics(self, job_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT stage,started_at,finished_at,duration_s,metrics_json FROM stage_metrics WHERE job_id=? ORDER BY started_at", (job_id,)).fetchall()
        return [{"stage": row["stage"], "started_at": row["started_at"], "finished_at": row["finished_at"], "duration_s": row["duration_s"], "metrics": json.loads(row["metrics_json"] or "{}")} for row in rows]

    def update_stage_metric(self, job_id: str, stage: str, started_at: str, metrics: dict[str, Any], finished_at: str | None = None, duration_s: float | None = None) -> None:
        with self._lock, self.connect() as conn:
            conn.execute(
                "INSERT INTO stage_metrics(job_id,stage,started_at,finished_at,duration_s,metrics_json) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(job_id,stage) DO UPDATE SET finished_at=excluded.finished_at,duration_s=excluded.duration_s,metrics_json=excluded.metrics_json",
                (job_id, stage, started_at, finished_at, duration_s, json.dumps(metrics)),
            )

    def update_job(self, job_id: str, **fields: Any) -> dict[str, Any]:
        allowed = {"state", "progress", "stage_message", "analysis", "provenance", "parameters", "error", "failure_report", "progress_detail", "parameter_usage", "cancel_requested", "delete_after_cancel", "deletion_requested_at", "approved_at", "processing_started_at", "processing_finished_at", "total_elapsed_s"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unsupported job fields: {sorted(unknown)}")
        encoded: dict[str, Any] = {}
        for key, value in fields.items():
            if key in {"analysis", "provenance", "parameters", "failure_report", "progress_detail", "parameter_usage"}:
                encoded[f"{key}_json"] = json.dumps(value)
            elif key in {"cancel_requested", "delete_after_cancel"}:
                encoded[key] = int(bool(value))
            else:
                encoded[key] = value
        encoded["updated_at"] = utc_now()
        assignments = ", ".join(f"{key}=?" for key in encoded)
        with self._lock, self.connect() as conn:
            conn.execute(f"UPDATE jobs SET {assignments} WHERE id=?", (*encoded.values(), job_id))
        job = self.get_job(job_id)
        if job is None:
            raise KeyError(job_id)
        return job

    def archive_revision(self, job: dict[str, Any], artifacts_path: str = "") -> int:
        with self._lock, self.connect() as conn:
            current = conn.execute(
                "SELECT COALESCE(MAX(revision), 0) FROM job_revisions WHERE job_id=?", (job["id"],)
            ).fetchone()[0]
            revision = int(current) + 1
            conn.execute(
                "INSERT INTO job_revisions(job_id,revision,parameters_json,analysis_json,provenance_json,artifacts_path,created_at) VALUES(?,?,?,?,?,?,?)",
                (
                    job["id"], revision, json.dumps(job["parameters"]),
                    json.dumps(job.get("analysis")) if job.get("analysis") is not None else None,
                    json.dumps(job.get("provenance") or {}), artifacts_path, utc_now(),
                ),
            )
        return revision

    def list_revisions(self, job_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT revision,parameters_json,analysis_json,provenance_json,artifacts_path,created_at FROM job_revisions WHERE job_id=? ORDER BY revision DESC",
                (job_id,),
            ).fetchall()
        return [
            {
                "revision": row["revision"], "parameters": json.loads(row["parameters_json"]),
                "analysis": json.loads(row["analysis_json"]) if row["analysis_json"] else None,
                "provenance": json.loads(row["provenance_json"]), "artifacts_path": row["artifacts_path"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def claim_next_job(self) -> dict[str, Any] | None:
        with self._lock, self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM jobs WHERE state='uploaded' AND cancel_requested=0 AND delete_after_cancel=0 ORDER BY created_at LIMIT 1"
            ).fetchone()
            if row is None:
                conn.commit()
                return None
            conn.execute(
                "UPDATE jobs SET state='preprocessing',progress=0.02,stage_message=?,processing_started_at=COALESCE(processing_started_at,?),updated_at=? WHERE id=?",
                ("Inspecting video", utc_now(), utc_now(), row["id"]),
            )
            conn.commit()
        return self.get_job(row["id"])

    def recover_interrupted_jobs(self) -> None:
        resumable = ("preprocessing", "classifying", "merging", "generating")
        with self._lock, self.connect() as conn:
            placeholders = ",".join("?" for _ in resumable)
            conn.execute(
                f"UPDATE jobs SET state='uploaded',progress=0,stage_message='Resuming after restart',updated_at=? WHERE state IN ({placeholders})",
                (utc_now(), *resumable),
            )

    def pending_deletions(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM jobs WHERE delete_after_cancel=1").fetchall()
        return [self._decode(row) for row in rows]

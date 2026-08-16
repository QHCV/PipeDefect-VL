from __future__ import annotations

import shutil
from pathlib import Path

from .config import settings


def _validated_job_directory(root: Path, job_id: str) -> Path:
    if not job_id or any(character not in "0123456789abcdef-" for character in job_id.lower()):
        raise ValueError("Invalid job identifier")
    resolved_root = root.resolve()
    target = (resolved_root / job_id).resolve()
    if target.parent != resolved_root or target == resolved_root:
        raise ValueError("Job cleanup target escaped its configured data root")
    return target


def purge_job_artifacts(job_id: str) -> list[str]:
    removed: list[str] = []
    for root in (settings.uploads_dir, settings.jobs_dir, settings.exports_dir):
        target = _validated_job_directory(root, job_id)
        if target.is_dir():
            shutil.rmtree(target)
            removed.append(str(target))
        elif target.is_file():
            target.unlink()
            removed.append(str(target))
    return removed

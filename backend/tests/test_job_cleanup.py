from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest

import app.job_cleanup as cleanup


def test_purge_removes_only_validated_job_directories(tmp_path: Path, monkeypatch) -> None:
    roots = [tmp_path / name for name in ("uploads", "jobs", "exports")]
    job_id = str(uuid.uuid4())
    for root in roots:
        (root / job_id).mkdir(parents=True)
        (root / job_id / "artifact.bin").write_bytes(b"test")
        (root / "keep").mkdir()
    monkeypatch.setattr(cleanup, "settings", SimpleNamespace(uploads_dir=roots[0], jobs_dir=roots[1], exports_dir=roots[2]))

    removed = cleanup.purge_job_artifacts(job_id)

    assert len(removed) == 3
    assert all(not (root / job_id).exists() for root in roots)
    assert all((root / "keep").is_dir() for root in roots)


@pytest.mark.parametrize("job_id", ["", "../outside", ".", "not/a/job", "*"])
def test_purge_rejects_untrusted_job_identifier(tmp_path: Path, monkeypatch, job_id: str) -> None:
    roots = [tmp_path / name for name in ("uploads", "jobs", "exports")]
    monkeypatch.setattr(cleanup, "settings", SimpleNamespace(uploads_dir=roots[0], jobs_dir=roots[1], exports_dir=roots[2]))
    with pytest.raises(ValueError):
        cleanup.purge_job_artifacts(job_id)

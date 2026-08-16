import json
import sys
from pathlib import Path

import numpy as np
import pytest
from safetensors.numpy import save_file

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from native_model_server.app import EnableRequest, ModelRuntime, app


def _model_files(tmp_path: Path, modules: list[str], score_shape: tuple[int, int] = (17, 2048)) -> tuple[Path, Path]:
    base = tmp_path / "base"
    adapter = tmp_path / "adapter"
    base.mkdir()
    adapter.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    save_file(
        {"base_model.model.score.weight": np.zeros(score_shape, dtype=np.float32)},
        adapter / "adapter_model.safetensors",
    )
    (adapter / "adapter_config.json").write_text(
        json.dumps({"task_type": "SEQ_CLS", "modules_to_save": modules}), encoding="utf-8"
    )
    return base, adapter


def test_native_classifier_validation_accepts_seq_cls_score_head(tmp_path: Path) -> None:
    base, adapter = _model_files(tmp_path, ["score"])
    ModelRuntime._validate(
        "classifier", EnableRequest(base_model_path=str(base), adapter_path=str(adapter))
    )


def test_native_classifier_validation_rejects_missing_score_head(tmp_path: Path) -> None:
    base, adapter = _model_files(tmp_path, [])
    with pytest.raises(ValueError, match="score head"):
        ModelRuntime._validate(
            "classifier", EnableRequest(base_model_path=str(base), adapter_path=str(adapter))
        )


def test_native_classifier_validation_rejects_wrong_score_shape(tmp_path: Path) -> None:
    base, adapter = _model_files(tmp_path, ["score"], score_shape=(16, 2048))
    with pytest.raises(ValueError, match=r"\(17, 2048\)"):
        ModelRuntime._validate(
            "classifier", EnableRequest(base_model_path=str(base), adapter_path=str(adapter))
        )


def test_native_api_exposes_unified_contract() -> None:
    paths = {route.path for route in app.routes}
    assert {"/health", "/v1/models", "/v1/classify", "/v1/chat/completions", "/v1/vision"}.issubset(paths)

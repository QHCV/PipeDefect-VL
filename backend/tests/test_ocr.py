from pathlib import Path
from types import SimpleNamespace

from PIL import Image

import app.ocr as ocr_module
from app.ocr import PaddleDistanceOcr, _text_score_pairs


def test_paddle_v3_result_shape_is_normalized() -> None:
    result = {"res": {"rec_texts": ["Distance: 12.4 m", "ignored"], "rec_scores": [0.97, 0.4]}}
    assert ("Distance: 12.4 m", 0.97) in _text_score_pairs(result)


def test_paddle_legacy_result_shape_is_normalized() -> None:
    result = [[[[0, 0], [1, 0], [1, 1], [0, 1]], ("21.6 m", 0.93)]]
    assert _text_score_pairs(result) == [("21.6 m", 0.93)]


def test_gpu_worker_result_is_parsed_and_audited(tmp_path: Path, monkeypatch) -> None:
    image_path = tmp_path / "distance.jpg"
    Image.new("RGB", (80, 40), "white").save(image_path)
    monkeypatch.setattr(PaddleDistanceOcr, "_variants", staticmethod(lambda path: [("original", Image.new("RGB", (80, 40), "white"))]))

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {
                "device": "gpu:0",
                "model": "PP-OCRv6_medium",
                "latency_ms": 12,
                "items": [{"raw_text": "Pipe segment 73568 5.3 m", "scores": [0.98], "boxes": [[[0, 0], [1, 0], [1, 1], [0, 1]]]}],
            }

    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def post(self, url, files):
            assert url.endswith("/v1/ocr")
            assert len(files) == 1
            return Response()

    monkeypatch.setattr(ocr_module.httpx, "Client", Client)
    monkeypatch.setattr(ocr_module, "settings", SimpleNamespace(ocr_worker_api_url="http://127.0.0.1:8002"))
    result = PaddleDistanceOcr()._read_gpu_worker(
        image_path,
        {"distance_vlm": {"image_variants": ["original"], "profile": "meters", "custom_regex": "", "ocr_min_confidence": 0.7, "consensus_tolerance_m": 0.2}},
    )
    assert result["accepted"] is True
    assert result["distance_m"] == 5.3
    assert result["attempt_log"][0]["engine"] == "ppocr_v6_gpu"
    assert result["attempt_log"][0]["device"] == "gpu:0"


def test_failed_gpu_text_is_preserved_for_baseline_ocr_vlm_fallback(tmp_path: Path, monkeypatch) -> None:
    image_path = tmp_path / "distance.jpg"
    Image.new("RGB", (80, 40), "white").save(image_path)
    ocr = PaddleDistanceOcr()
    monkeypatch.setattr(ocr, "_read_gpu_worker", lambda *_: {
        "accepted": False, "raw_text": "5.3 m", "attempt_log": [
            {"engine": "ppocr_v6_gpu", "raw_text": "5.3 m", "accepted": False}
        ]
    })
    monkeypatch.setattr(ocr, "_read_worker", lambda *_: {
        "accepted": False, "reason": "ocr_no_reliable_reading", "attempt_log": [
            {"engine": "ocr", "raw_text": "Pipe segment 73568", "accepted": False}
        ]
    })
    result = ocr.read(image_path, {"distance_vlm": {"ocr_device": "gpu:0", "cpu_fallback": True}})
    assert result["fallback_stage"] == "baseline_ocr"
    assert "5.3 m" in result["raw_text"]
    assert len(result["attempt_log"]) == 2

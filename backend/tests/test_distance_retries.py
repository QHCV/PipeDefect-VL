from __future__ import annotations

import asyncio
import json
from pathlib import Path

from PIL import Image

import app.inference as inference_module
from app.config import clone_default_parameters
from app.inference import DistanceVlmClient


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self.payload


class FakeClient:
    responses: list[dict] = []
    calls: list[dict] = []

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args) -> None:
        return None

    async def post(self, *args, **kwargs) -> FakeResponse:
        self.calls.append({"args": args, "kwargs": kwargs})
        return FakeResponse(self.responses.pop(0))


def response(detected: bool, value: float | None, confidence: float) -> dict:
    content = json.dumps({
        "detected": detected,
        "raw_text": f"{value} m" if value is not None else "",
        "distance_m": value,
        "unit": "m" if value is not None else None,
        "confidence": confidence,
    })
    return {"content": content}


def test_distance_retries_not_detected_and_low_confidence_before_edge_consensus(tmp_path: Path, monkeypatch) -> None:
    image = tmp_path / "frame.jpg"
    Image.new("RGB", (320, 180), "black").save(image)
    FakeClient.responses = [
        response(False, None, 0.1),
        response(True, 12.3, 0.2),
        response(True, 12.3, 0.95), response(True, 12.3, 0.94),
        response(False, None, 0.1), response(False, None, 0.1),
    ]
    monkeypatch.setattr(inference_module.httpx, "AsyncClient", FakeClient)
    client = DistanceVlmClient(url="http://localhost:8001", model="test")
    client.provider = "native"
    parameters = clone_default_parameters()
    parameters["distance_vlm"]["ocr_enabled"] = False
    result = asyncio.run(client.read_distance(image, parameters))
    assert result["accepted"] is True
    assert result["distance_m"] == 12.3
    assert result["attempts"] == 3
    assert [item["image_variant"] for item in result["attempt_log"]] == [
        "original", "enhanced_full", "edge_top", "edge_bottom", "edge_left", "edge_right"
    ]
    assert result["attempt_log"][0]["reason"] == "distance_not_detected"
    assert result["attempt_log"][1]["reason"] == "low_confidence"


def test_conflicting_edge_readings_are_rejected(tmp_path: Path, monkeypatch) -> None:
    image = tmp_path / "frame.jpg"
    Image.new("RGB", (320, 180), "black").save(image)
    FakeClient.responses = [
        response(False, None, 0.1), response(False, None, 0.1),
        response(True, 12.3, 0.95), response(True, 15.0, 0.95),
        response(False, None, 0.1), response(False, None, 0.1),
    ]
    monkeypatch.setattr(inference_module.httpx, "AsyncClient", FakeClient)
    client = DistanceVlmClient(url="http://localhost:8001", model="test")
    client.provider = "native"
    parameters = clone_default_parameters()
    parameters["distance_vlm"]["ocr_enabled"] = False
    result = asyncio.run(client.read_distance(image, parameters))
    assert result["accepted"] is False
    assert result["reason"] == "intra_frame_conflict"


def test_fusion_request_contains_image_and_untrusted_ocr_evidence(tmp_path: Path, monkeypatch) -> None:
    image = tmp_path / "frame.jpg"
    Image.new("RGB", (320, 180), "black").save(image)
    FakeClient.calls = []
    FakeClient.responses = [{"content": "65.80 m"}]
    monkeypatch.setattr(inference_module.httpx, "AsyncClient", FakeClient)
    client = DistanceVlmClient(url="http://localhost:8001", model="test")
    client.provider = "native"
    parameters = clone_default_parameters()
    ocr = {"attempt_log": [{"image_variant": "subtitle_roi", "raw_text": "Distance 65.8 m", "boxes": [[1, 2, 3, 4]], "confidence": 0.91, "distance_m": 65.8}]}
    result = asyncio.run(client._read_vlm_fusion(image, ocr, {"distance_m": 66.0, "raw_response": "66.0 m"}, parameters))
    assert result["distance_m"] == 65.8
    assert result["resolution_level"] == "provisional_vlm_best"
    call = FakeClient.calls[0]["kwargs"]
    assert "image" in call["files"]
    assert "<OCR_EVIDENCE>" in call["data"]["prompt"]
    assert "boxes" in call["data"]["prompt"] and "65.8" in call["data"]["prompt"]

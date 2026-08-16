from __future__ import annotations

import io
import os
import time
from threading import Lock
from typing import Any

import numpy as np
import paddle
from fastapi import FastAPI, File, UploadFile
from paddleocr import PaddleOCR
from PIL import Image


APP_VERSION = "1.0.8"
DEVICE = os.getenv("PIPEDEFECT_OCR_DEVICE", "gpu:0")
DET_MODEL = "PP-OCRv6_medium_det"
REC_MODEL = "PP-OCRv6_medium_rec"

app = FastAPI(title="PipeDefect-VL OCR Worker", version=APP_VERSION)
_engine: PaddleOCR | None = None
_lock = Lock()


def _gpu_kernel_check() -> dict[str, Any]:
    cuda_build = bool(paddle.device.is_compiled_with_cuda())
    count = int(paddle.device.cuda.device_count()) if cuda_build else 0
    kernel_ok = False
    if DEVICE.startswith("gpu") and cuda_build and count:
        paddle.set_device(DEVICE)
        result = paddle.to_tensor([2.0]) * paddle.to_tensor([3.0])
        kernel_ok = float(result.numpy()[0]) == 6.0
    return {"cuda_build": cuda_build, "cuda_device_count": count, "cuda_kernel_ok": kernel_ok}


def _get_engine() -> PaddleOCR:
    global _engine
    with _lock:
        if _engine is None:
            _engine = PaddleOCR(
                device=DEVICE,
                text_detection_model_name=DET_MODEL,
                text_recognition_model_name=REC_MODEL,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
        return _engine


def _extract(result: Any) -> tuple[list[str], list[float], list[Any]]:
    texts: list[str] = []
    scores: list[float] = []
    boxes: list[Any] = []
    # PaddleOCR 3.7 returns one OCRResult mapping for each input image. Older
    # releases sometimes returned a nested list, so accept both shapes.
    pages = result if isinstance(result, (list, tuple)) else [result]
    for page in pages:
        payload = getattr(page, "json", page)
        if callable(payload):
            payload = payload()
        if isinstance(payload, dict) and "res" in payload and isinstance(payload["res"], dict):
            payload = payload["res"]
        if not isinstance(payload, dict):
            continue
        page_texts = payload.get("rec_texts") or []
        page_scores = payload.get("rec_scores") or []
        page_boxes = payload.get("rec_boxes") or payload.get("dt_polys") or []
        for index, text in enumerate(page_texts):
            texts.append(str(text))
            scores.append(float(page_scores[index]) if index < len(page_scores) else 0.0)
            boxes.append(page_boxes[index].tolist() if index < len(page_boxes) and hasattr(page_boxes[index], "tolist") else (page_boxes[index] if index < len(page_boxes) else None))
    return texts, scores, boxes


@app.get("/health")
def health() -> dict[str, Any]:
    check = _gpu_kernel_check()
    return {
        "status": "ok" if check["cuda_kernel_ok"] else "degraded",
        "app_version": APP_VERSION,
        "device": DEVICE,
        "paddle_version": paddle.__version__,
        "paddleocr_models": {"detection": DET_MODEL, "recognition": REC_MODEL},
        **check,
    }


@app.post("/v1/ocr")
async def recognize(images: list[UploadFile] = File(...)) -> dict[str, Any]:
    started = time.perf_counter()
    decoded = [np.asarray(Image.open(io.BytesIO(await image.read())).convert("RGB")) for image in images]
    engine = _get_engine()
    with _lock:
        outputs = engine.predict(decoded)
    items = []
    # Paddle may return a flat page list for a batch. Preserve request order.
    if len(decoded) == 1:
        outputs = [outputs]
    for index, result in enumerate(outputs):
        texts, scores, boxes = _extract(result)
        items.append({"index": index, "texts": texts, "scores": scores, "boxes": boxes, "raw_text": " ".join(texts)})
    return {
        "items": items,
        "device": DEVICE,
        "model": "PP-OCRv6_medium",
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }

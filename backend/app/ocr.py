from __future__ import annotations

import multiprocessing
import threading
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageFilter, ImageOps
import httpx

from .algorithms import parse_distance
from .config import settings


def _text_score_pairs(value: Any) -> list[tuple[str, float]]:
    """Normalize PaddleOCR 2.x and 3.x result containers."""
    pairs: list[tuple[str, float]] = []
    if value is None:
        return pairs
    if hasattr(value, "json"):
        try:
            value = value.json
        except Exception:
            pass
    if isinstance(value, dict):
        texts = value.get("rec_texts") or value.get("texts")
        scores = value.get("rec_scores") or value.get("scores")
        if isinstance(texts, list):
            for index, text in enumerate(texts):
                score = scores[index] if isinstance(scores, list) and index < len(scores) else 0.0
                pairs.append((str(text), float(score)))
        for nested in value.values():
            if isinstance(nested, (dict, list, tuple)):
                pairs.extend(_text_score_pairs(nested))
        return pairs
    if isinstance(value, (list, tuple)):
        if len(value) == 2 and isinstance(value[0], str) and isinstance(value[1], (int, float)):
            return [(value[0], float(value[1]))]
        if len(value) == 2 and isinstance(value[1], (list, tuple)) and len(value[1]) >= 2 and isinstance(value[1][0], str):
            return [(str(value[1][0]), float(value[1][1]))]
        for nested in value:
            pairs.extend(_text_score_pairs(nested))
    return pairs


class PaddleDistanceOcr:
    """CPU PaddleOCR adapter isolated from the FastAPI process.

    Paddle's native Windows runtime can terminate the interpreter on an access
    violation. A single serialized worker keeps those failures outside the Web
    API process and is recreated after a crash or timeout.
    """

    _instance: Any = None
    _error: str | None = None
    _lock = threading.Lock()
    _worker: Any = None
    _worker_connection: Any = None
    _worker_lock = threading.Lock()
    _disabled_until = 0.0
    _last_worker_failure = ""

    @classmethod
    def _engine(cls) -> Any:
        with cls._lock:
            if cls._instance is not None:
                return cls._instance
            if cls._error is not None:
                raise RuntimeError(cls._error)
            try:
                from paddleocr import PaddleOCR
                try:
                    cls._instance = PaddleOCR(
                        device="cpu",
                        use_doc_orientation_classify=False,
                        use_doc_unwarping=False,
                        use_textline_orientation=False,
                    )
                except TypeError:
                    cls._instance = PaddleOCR(use_angle_cls=False, lang="en", use_gpu=False)
            except Exception as exc:
                cls._error = f"{type(exc).__name__}: {exc}"
                raise RuntimeError(cls._error) from exc
            return cls._instance

    @staticmethod
    def _variants(path: Path) -> list[tuple[str, Image.Image]]:
        with Image.open(path) as source:
            image = source.convert("RGB")
        enhanced = ImageEnhance.Contrast(image).enhance(1.7)
        enhanced = ImageEnhance.Sharpness(enhanced).enhance(1.6).filter(ImageFilter.SHARPEN)
        width, height = image.size
        subtitle = image.crop((0, int(height * 0.48), width, height))
        clahe_approximation = ImageOps.equalize(image.convert("L")).convert("RGB")
        return [
            ("original", image),
            ("subtitle_roi", subtitle.resize((width * 2, max(2, subtitle.height * 2)), Image.Resampling.LANCZOS)),
            ("clahe", clahe_approximation),
            ("sharpen_upscale", enhanced.resize((width * 2, height * 2), Image.Resampling.LANCZOS)),
        ]

    def _read_local(self, image_path: Path, parameters: dict[str, Any]) -> dict[str, Any]:
        distance = parameters["distance_vlm"]
        profile = str(distance.get("profile", "meters"))
        custom_regex = str(distance.get("custom_regex", ""))
        threshold = float(distance.get("ocr_min_confidence", 0.70))
        attempts: list[dict[str, Any]] = []
        try:
            engine = self._engine()
            import numpy as np
        except Exception as exc:
            return {"accepted": False, "detected": False, "distance_m": None, "confidence": 0.0, "reason": "ocr_unavailable", "engine_error": str(exc), "attempt_log": attempts, "engine": "ocr"}

        candidates: list[dict[str, Any]] = []
        for variant, image in self._variants(image_path):
            try:
                if hasattr(engine, "predict"):
                    result = engine.predict(np.asarray(image))
                else:
                    result = engine.ocr(np.asarray(image), cls=False)
                pairs = _text_score_pairs(result)
                combined = " ".join(text for text, _ in pairs).strip()
                value = parse_distance(combined, profile, custom_regex)
                confidence = max((score for _, score in pairs), default=0.0)
                accepted = value is not None and confidence >= threshold
                item = {
                    "engine": "ocr", "image_variant": variant, "raw_text": combined,
                    "distance_m": value, "unit": "m" if value is not None else None,
                    "confidence": confidence, "detected": value is not None, "accepted": accepted,
                    "reason": None if accepted else ("ocr_distance_not_detected" if value is None else "ocr_low_confidence"),
                }
                attempts.append(item)
                if accepted:
                    candidates.append(item)
            except Exception as exc:
                attempts.append({"engine": "ocr", "image_variant": variant, "accepted": False, "reason": f"ocr_error:{type(exc).__name__}", "detail": str(exc)[:240]})

        if not candidates:
            return {"accepted": False, "detected": False, "distance_m": None, "confidence": 0.0, "reason": "ocr_no_reliable_reading", "attempt_log": attempts, "engine": "ocr"}
        tolerance = float(distance.get("consensus_tolerance_m", 0.20))
        values = [float(item["distance_m"]) for item in candidates]
        if max(values) - min(values) > tolerance:
            return {"accepted": False, "detected": False, "distance_m": None, "confidence": 0.0, "reason": "ocr_intra_frame_conflict", "attempt_log": attempts, "engine": "ocr"}
        best = max(candidates, key=lambda item: float(item["confidence"]))
        return {**best, "attempt_log": attempts}

    @classmethod
    def _stop_worker(cls) -> None:
        connection, worker = cls._worker_connection, cls._worker
        cls._worker_connection = None
        cls._worker = None
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
        if worker is not None and worker.is_alive():
            worker.terminate()
            worker.join(timeout=2)

    @classmethod
    def _ensure_worker(cls) -> Any:
        if cls._worker is not None and cls._worker.is_alive() and cls._worker_connection is not None:
            return cls._worker_connection
        cls._stop_worker()
        context = multiprocessing.get_context("spawn")
        parent_connection, child_connection = context.Pipe()
        worker = context.Process(target=_ocr_worker_main, args=(child_connection,), daemon=True, name="PipeDefect-OCR")
        worker.start()
        child_connection.close()
        cls._worker = worker
        cls._worker_connection = parent_connection
        return parent_connection

    def read(self, image_path: Path, parameters: dict[str, Any]) -> dict[str, Any]:
        config = parameters.get("distance_vlm", {})
        if str(config.get("ocr_device", "gpu:0")) == "gpu:0":
            remote = self._read_gpu_worker(image_path, parameters)
            if remote.get("accepted") or not bool(config.get("cpu_fallback", True)):
                return remote
            fallback = self._read_worker(image_path, parameters)
            fallback["degraded"] = True
            fallback["gpu_worker_result"] = remote
            gpu_attempts = list(remote.get("attempt_log", []))
            cpu_attempts = list(fallback.get("attempt_log", []))
            fallback["attempt_log"] = gpu_attempts + cpu_attempts
            # Preserve every OCR character stream for the constrained VLM text
            # fallback.  Previously a failed CPU pass could hide useful text
            # produced by the GPU worker.
            raw_parts = [
                str(item.get("raw_text", "")).strip()
                for item in fallback["attempt_log"]
                if str(item.get("raw_text", "")).strip()
            ]
            if str(fallback.get("raw_text", "")).strip():
                raw_parts.append(str(fallback["raw_text"]).strip())
            fallback["raw_text"] = "\n".join(dict.fromkeys(raw_parts))
            fallback["fallback_stage"] = "baseline_ocr"
            return fallback
        return self._read_worker(image_path, parameters)

    def _read_gpu_worker(self, image_path: Path, parameters: dict[str, Any]) -> dict[str, Any]:
        config = parameters.get("distance_vlm", {})
        started = time.perf_counter()
        try:
            enabled_variants = set(config.get("image_variants") or ["original"])
            variants = [(name, image) for name, image in self._variants(image_path) if name in enabled_variants]
            files = []
            for name, image in variants:
                import io
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=95)
                files.append(("images", (f"{image_path.stem}-{name}.jpg", buffer.getvalue(), "image/jpeg")))
            with httpx.Client(timeout=float(config.get("ocr_timeout_s", 120))) as client:
                response = client.post(
                    f"{settings.ocr_worker_api_url.rstrip('/')}/v1/ocr",
                    files=files,
                )
            response.raise_for_status()
            body = response.json()
            attempts = []
            accepted_items = []
            for (variant_name, _), item in zip(variants, body["items"], strict=True):
                raw_text = str(item.get("raw_text", ""))
                value = parse_distance(raw_text, str(config.get("profile", "meters")), str(config.get("custom_regex", "")))
                confidence = max((float(score) for score in item.get("scores", [])), default=0.0)
                accepted = value is not None and confidence >= float(config.get("ocr_min_confidence", 0.7))
                attempt = {
                    "engine": "ppocr_v6_gpu", "image_variant": variant_name, "raw_text": raw_text,
                    "distance_m": value, "confidence": confidence, "accepted": accepted,
                    "device": body.get("device"), "model": body.get("model"), "boxes": item.get("boxes", []),
                    "latency_ms": body.get("latency_ms", round((time.perf_counter() - started) * 1000)),
                    "reason": None if accepted else ("ocr_distance_not_detected" if value is None else "ocr_low_confidence"),
                }
                attempts.append(attempt)
                if accepted:
                    accepted_items.append(attempt)
            if not accepted_items:
                return {"accepted": False, "detected": False, "distance_m": None, "confidence": 0.0, "reason": "ocr_no_reliable_reading", "engine": "ocr", "attempt_log": attempts}
            values = [float(item["distance_m"]) for item in accepted_items]
            if max(values) - min(values) > float(config.get("consensus_tolerance_m", 0.2)):
                return {"accepted": False, "detected": False, "distance_m": None, "confidence": 0.0, "reason": "ocr_intra_frame_conflict", "engine": "ocr", "attempt_log": attempts}
            best = max(accepted_items, key=lambda item: float(item["confidence"]))
            return {**best, "detected": True, "unit": "m", "attempt_log": attempts, "engine": "ocr"}
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            return _worker_failure("ocr_gpu_worker_unavailable", f"{type(exc).__name__}: {str(exc)[:240]}")

    def _read_worker(self, image_path: Path, parameters: dict[str, Any]) -> dict[str, Any]:
        timeout = max(30.0, float(parameters.get("distance_vlm", {}).get("ocr_timeout_s", 90.0)))
        with self._worker_lock:
            if time.monotonic() < self._disabled_until:
                return _worker_failure("ocr_circuit_open", self._last_worker_failure or "OCR worker is cooling down")
            connection = self._ensure_worker()
            try:
                connection.send({"image_path": str(image_path), "parameters": parameters})
                if not connection.poll(timeout):
                    self._stop_worker()
                    self._last_worker_failure = f"OCR exceeded {timeout:.0f} seconds"
                    self._disabled_until = time.monotonic() + 300.0
                    return _worker_failure("ocr_worker_timeout", f"OCR exceeded {timeout:.0f} seconds")
                response = connection.recv()
                if not isinstance(response, dict):
                    return _worker_failure("ocr_worker_invalid_response", "OCR worker returned a non-object response")
                self._disabled_until = 0.0
                self._last_worker_failure = ""
                return response
            except (EOFError, BrokenPipeError, ConnectionError, OSError) as exc:
                exit_code = self._worker.exitcode if self._worker is not None else None
                self._stop_worker()
                self._last_worker_failure = f"{type(exc).__name__}; exit_code={exit_code}"
                self._disabled_until = time.monotonic() + 300.0
                return _worker_failure("ocr_worker_crashed", self._last_worker_failure)


def _worker_failure(reason: str, detail: str) -> dict[str, Any]:
    return {
        "accepted": False,
        "detected": False,
        "distance_m": None,
        "confidence": 0.0,
        "reason": reason,
        "engine_error": detail,
        "attempt_log": [],
        "engine": "ocr",
    }


def _ocr_worker_main(connection: Any) -> None:
    adapter = PaddleDistanceOcr()
    try:
        while True:
            request = connection.recv()
            image_path = Path(str(request["image_path"]))
            parameters = dict(request["parameters"])
            try:
                connection.send(adapter._read_local(image_path, parameters))
            except Exception as exc:
                connection.send(_worker_failure("ocr_worker_error", f"{type(exc).__name__}: {exc}"))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        try:
            connection.close()
        except Exception:
            pass

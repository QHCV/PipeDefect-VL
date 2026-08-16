from __future__ import annotations

import asyncio
import gc
import io
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field
from PIL import Image

from backend.app.classifier_contract import (
    CLASSIFIER_CONTRACT_HASH,
    CLASSIFIER_LABEL_CODES,
    classifier_messages,
)

LABEL_CODES = list(CLASSIFIER_LABEL_CODES)
ROOT = Path(__file__).resolve().parents[1]


class EnableRequest(BaseModel):
    base_model_path: str = str(ROOT / "models" / "Qwen3.5-2B")
    adapter_path: str = str(ROOT / "models" / "WZPipe_cls" / "checkpoint-8460")
    model: str = "Qwen3.5-2B"
    dtype: str = Field(default="bfloat16", pattern="^(bfloat16|float16|float32)$")
    device: str = Field(default="cuda", pattern="^(cuda|cpu|auto)$")


class ModelRuntime:
    """One-GPU runtime that swaps classifier and VLM families between stages."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.enabled: set[str] = set()
        self.configs: dict[str, EnableRequest] = {}
        self.loaded_family: str | None = None
        self.model: Any = None
        self.processor: Any = None
        self.processor_base_path: str | None = None
        self.loaded_at: float | None = None
        self.last_error: str | None = None

    @staticmethod
    def _validate(role: str, config: EnableRequest) -> None:
        base = Path(config.base_model_path)
        if not (base / "config.json").is_file():
            raise ValueError(f"Base model config not found: {base / 'config.json'}")
        if role == "classifier":
            adapter = Path(config.adapter_path)
            for filename in ("adapter_config.json", "adapter_model.safetensors"):
                if not (adapter / filename).is_file():
                    raise ValueError(f"Classifier adapter file not found: {adapter / filename}")
            adapter_config = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))
            if adapter_config.get("task_type") != "SEQ_CLS":
                raise ValueError("Classifier adapter task_type must be SEQ_CLS")
            if "score" not in adapter_config.get("modules_to_save", []):
                raise ValueError("Classifier adapter must contain the score head")
            from safetensors import safe_open
            with safe_open(adapter / "adapter_model.safetensors", framework="numpy") as weights:
                score_keys = [key for key in weights.keys() if key.endswith("score.weight")]
                score_shapes = [tuple(weights.get_slice(key).get_shape()) for key in score_keys]
            if (17, 2048) not in score_shapes:
                raise ValueError(
                    f"Classifier adapter must contain score.weight shaped (17, 2048); found {score_shapes or 'none'}"
                )

    def enable(self, role: str, config: EnableRequest) -> dict[str, Any]:
        self._validate(role, config)
        with self.lock:
            self.configs[role] = config
            self.enabled.add(role)
            self.last_error = None
        # Load immediately so enabled always means callable.
        self.ensure_loaded(role)
        return self.status()

    def configure_defaults(self) -> None:
        base_model_path = os.getenv("PIPEVISION_BASE_MODEL", str(ROOT / "models" / "Qwen3.5-2B"))
        adapter_path = os.getenv("PIPEVISION_ADAPTER", str(ROOT / "models" / "WZPipe_cls" / "checkpoint-8460"))
        classifier = EnableRequest(
            base_model_path=base_model_path,
            adapter_path=adapter_path,
            model="Qwen3.5-2B-LoRA-classifier",
        )
        language_model = EnableRequest(
            base_model_path=base_model_path,
            adapter_path="",
            model="Qwen3.5-2B",
        )
        self._validate("classifier", classifier)
        with self.lock:
            self.configs.update({"classifier": classifier, "report": language_model, "distance": language_model})
            self.enabled.update({"classifier", "report", "distance"})

    def disable(self, role: str) -> dict[str, Any]:
        with self.lock:
            self.enabled.discard(role)
            family = "classifier" if role == "classifier" else "vlm"
            family_still_required = any(("classifier" if item == "classifier" else "vlm") == family for item in self.enabled)
            if self.loaded_family == family and not family_still_required:
                self._unload()
        return self.status()

    def _unload(self, *, clear_processor: bool = False) -> None:
        self.model = None
        if clear_processor:
            self.processor = None
            self.processor_base_path = None
        self.loaded_family = None
        self.loaded_at = None
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass

    @staticmethod
    def _torch_dtype(torch: Any, dtype: str) -> Any:
        return {"bfloat16": torch.bfloat16, "float16": torch.float16, "float32": torch.float32}[dtype]

    def ensure_loaded(self, role: str) -> None:
        if role not in self.enabled:
            raise RuntimeError(f"{role} model is disabled")
        family = "classifier" if role == "classifier" else "vlm"
        with self.lock:
            if self.loaded_family == family and self.model is not None:
                return
            self._unload()
            config = self.configs[role]
            try:
                import torch
                from transformers import AutoModelForMultimodalLM, AutoModelForSequenceClassification, AutoProcessor
                device_map = "auto" if config.device in {"auto", "cuda"} else None
                common = {
                    "torch_dtype": self._torch_dtype(torch, config.dtype),
                    "device_map": device_map,
                    "trust_remote_code": True,
                    "local_files_only": True,
                }
                if self.processor is None or self.processor_base_path != config.base_model_path:
                    self.processor = AutoProcessor.from_pretrained(
                        config.base_model_path, trust_remote_code=True, local_files_only=True, max_pixels=262144
                    )
                    self.processor_base_path = config.base_model_path
                if family == "classifier":
                    from peft import PeftModel
                    base_model = AutoModelForSequenceClassification.from_pretrained(
                        config.base_model_path,
                        num_labels=17,
                        problem_type="multi_label_classification",
                        **common,
                    )
                    self.model = PeftModel.from_pretrained(base_model, config.adapter_path, is_trainable=False)
                    tokenizer = getattr(self.processor, "tokenizer", None)
                    if tokenizer is not None and tokenizer.pad_token_id is None:
                        if tokenizer.eos_token_id is None:
                            raise RuntimeError("Classifier batching requires an EOS or padding token")
                        tokenizer.pad_token = tokenizer.eos_token
                    if tokenizer is not None:
                        # Right padding preserves the single-frame token positions;
                        # the classifier pools the last non-padding token.
                        tokenizer.padding_side = "right"
                        # PEFT wraps the sequence-classification model in multiple
                        # modules. Transformers reads pad_token_id from the concrete
                        # classifier module, so propagate it to every owned config.
                        for module in self.model.modules():
                            module_config = getattr(module, "config", None)
                            if module_config is not None and hasattr(module_config, "pad_token_id"):
                                module_config.pad_token_id = tokenizer.pad_token_id
                    score_shapes = {
                        tuple(parameter.shape)
                        for name, parameter in self.model.named_parameters()
                        if (name.endswith("score.weight") or ".score." in name) and name.endswith("weight")
                    }
                    if (17, 2048) not in score_shapes:
                        raise RuntimeError(f"Expected score head shape (17, 2048), found {sorted(score_shapes) or 'none'}")
                else:
                    self.model = AutoModelForMultimodalLM.from_pretrained(config.base_model_path, **common)
                if config.device == "cpu":
                    self.model.to("cpu")
                self.model.eval()
                self.loaded_family = family
                self.loaded_at = time.time()
                self.last_error = None
            except Exception as exc:
                self._unload(clear_processor=True)
                self.enabled.discard(role)
                self.last_error = f"{type(exc).__name__}: {exc}"
                raise

    def status(self) -> dict[str, Any]:
        return {
            "enabled": sorted(self.enabled),
            "loaded_family": self.loaded_family,
            "loaded_at": self.loaded_at,
            "last_error": self.last_error,
            "cuda_available": self._cuda_available(),
            "gpu": self._gpu_name(),
            "gpu_memory_allocated_gb": self._gpu_memory_allocated_gb(),
        }

    @staticmethod
    def _cuda_available() -> bool:
        try:
            import torch
            return bool(torch.cuda.is_available())
        except ImportError:
            return False

    @staticmethod
    def _gpu_name() -> str | None:
        try:
            import torch
            return torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
        except ImportError:
            return None

    @staticmethod
    def _gpu_memory_allocated_gb() -> float:
        try:
            import torch
            return round(torch.cuda.memory_allocated(0) / 1024**3, 3) if torch.cuda.is_available() else 0.0
        except ImportError:
            return 0.0


runtime = ModelRuntime()


def _move_inputs(inputs: Any, device: Any, torch: Any) -> dict[str, Any]:
    moved: dict[str, Any] = {}
    for key, value in inputs.items():
        if not isinstance(value, torch.Tensor):
            moved[key] = value
            continue
        if value.device.type == "cpu" and getattr(device, "type", str(device).split(":", 1)[0]) == "cuda":
            value = value.pin_memory()
        moved[key] = value.to(device, non_blocking=True)
    return moved


@asynccontextmanager
async def lifespan(_: FastAPI):
    runtime.configure_defaults()
    if os.getenv("PIPEVISION_PRELOAD", "classifier") == "classifier":
        await asyncio.to_thread(runtime.ensure_loaded, "classifier")
    yield
    runtime._unload(clear_processor=True)


app = FastAPI(title="PipeDefect-VL Native Model API", version="1.0.8", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, Any]:
    status = runtime.status()
    return {
        "status": "ok" if status["loaded_family"] else "loading",
        "architecture": "one-backbone-dual-head",
        "models": ["Qwen3.5-2B-LoRA-classifier", "Qwen3.5-2B"],
        "classification_labels": 17,
        "app_version": "1.0.8",
        "classifier_contract_hash": CLASSIFIER_CONTRACT_HASH,
        **status,
    }


@app.get("/v1/models")
def models() -> dict[str, Any]:
    return {
        "object": "list",
        "data": [
            {"id": "Qwen3.5-2B-LoRA-classifier", "object": "model", "owned_by": "local"},
            {"id": "Qwen3.5-2B", "object": "model", "owned_by": "local"},
        ],
    }


@app.post("/admin/models/{role}/enable")
def enable_model(role: str, request: EnableRequest) -> dict[str, Any]:
    if role not in {"classifier", "report", "distance"}:
        raise HTTPException(404, "Unknown model role")
    try:
        return {"ok": True, "role": role, **runtime.enable(role, request)}
    except Exception as exc:
        raise HTTPException(503, f"Model load failed: {exc}") from exc


@app.post("/admin/models/{role}/disable")
def disable_model(role: str) -> dict[str, Any]:
    if role not in {"classifier", "report", "distance"}:
        raise HTTPException(404, "Unknown model role")
    return {"ok": True, "role": role, **runtime.disable(role)}


@app.post("/v1/classify")
async def classify(
    image: UploadFile | None = File(default=None),
    images: list[UploadFile] | None = File(default=None),
    classifier_contract_hash: str = Form(CLASSIFIER_CONTRACT_HASH),
    model_name: str = Form("Qwen3.5-2B-LoRA-classifier"),
    automatic_oom_backoff: bool = Form(True),
) -> dict[str, Any]:
    try:
        import torch
        if classifier_contract_hash != CLASSIFIER_CONTRACT_HASH:
            raise HTTPException(409, detail={
                "code": "CLASSIFIER_CONTRACT_MISMATCH",
                "message": "Classifier input contract does not match the trained prompt.",
                "expected_hash": CLASSIFIER_CONTRACT_HASH,
                "received_hash": classifier_contract_hash,
            })
        uploads = list(images or ([] if image is None else [image]))
        if not uploads:
            raise HTTPException(422, "At least one image is required")
        frames = [Image.open(io.BytesIO(await upload.read())).convert("RGB") for upload in uploads]

        kernel_batch = max(1, min(16, int(os.getenv("PIPEDEFECT_CLASSIFIER_KERNEL_BATCH", "8"))))
        telemetry = {"oom_backoff_count": 0, "minimum_batch": max(len(frames), kernel_batch)}

        def infer_batch(batch: list[Image.Image], target_batch: int | None = None) -> list[dict[str, Any]]:
            with runtime.lock:
                runtime.ensure_loaded("classifier")
                requested_count = len(batch)
                target_batch = max(requested_count, target_batch or kernel_batch)
                telemetry["minimum_batch"] = min(telemetry["minimum_batch"], target_batch)
                # Keep CUDA kernel shapes stable for batch-equivalent BF16 output.
                # Synthetic padding duplicates are discarded before returning.
                kernel_frames = batch + [batch[-1]] * (target_batch - requested_count)
                conversations = [classifier_messages(frame) for frame in kernel_frames]
                try:
                    processor_started = time.perf_counter()
                    inputs = runtime.processor.apply_chat_template(
                        conversations, add_generation_prompt=False, tokenize=True, return_dict=True,
                        return_tensors="pt", padding=True,
                    )
                    processor_ms = round((time.perf_counter() - processor_started) * 1000, 2)
                    inputs = _move_inputs(inputs, next(runtime.model.parameters()).device, torch)
                    forward_started = time.perf_counter()
                    with torch.inference_mode():
                        logits = runtime.model(**inputs).logits
                        if logits.ndim == 3:
                            logits = logits[:, -1, :]
                        probabilities_batch = torch.sigmoid(logits.float()).cpu().tolist()
                        logits_batch = logits.float().cpu().tolist()
                    forward_ms = round((time.perf_counter() - forward_started) * 1000, 2)
                    results = [
                        {"probabilities": probabilities, "scores": dict(zip(LABEL_CODES, probabilities, strict=True)), "logits": raw_logits, "processor_ms": processor_ms, "forward_ms": forward_ms}
                        for probabilities, raw_logits in zip(probabilities_batch, logits_batch, strict=True)
                    ]
                    return results[:requested_count]
                except torch.cuda.OutOfMemoryError:
                    if not automatic_oom_backoff:
                        raise
                    torch.cuda.empty_cache()
                    telemetry["oom_backoff_count"] += 1
                    if target_batch > requested_count:
                        return infer_batch(batch, max(requested_count, target_batch // 2))
                    if requested_count == 1:
                        raise
                    middle = len(batch) // 2
                    return infer_batch(batch[:middle], len(batch[:middle])) + infer_batch(batch[middle:], len(batch[middle:]))

        items = await asyncio.to_thread(infer_batch, frames)
        common = {
            "object": "classification", "model": model_name,
            "checkpoint": Path(runtime.configs["classifier"].adapter_path).name,
            "labels": LABEL_CODES, "classifier_contract_hash": CLASSIFIER_CONTRACT_HASH,
            "requested_batch": len(frames), "actual_batch": telemetry["minimum_batch"],
            "oom_backoff_count": telemetry["oom_backoff_count"],
        }
        if image is not None and not images and len(items) == 1:
            return {**common, **items[0]}
        return {**common, "batch_size": len(items), "items": [{**item, "request_id": f"cls-{int(time.time()*1000)}-{index}"} for index, item in enumerate(items)]}
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Classifier inference failed: {type(exc).__name__}: {exc}") from exc


def _generate_batch(message_batches: list[list[dict[str, Any]]], *, max_tokens: int, temperature: float, top_p: float) -> list[str]:
    import torch
    with runtime.lock:
        runtime.ensure_loaded("report")
        try:
            inputs = runtime.processor.apply_chat_template(
                message_batches, add_generation_prompt=True, tokenize=True, return_dict=True,
                return_tensors="pt", padding=True,
            )
            inputs = _move_inputs(inputs, next(runtime.model.parameters()).device, torch)
            with torch.inference_mode():
                output = runtime.model.generate(
                    **inputs, max_new_tokens=min(max_tokens, 1200), do_sample=temperature > 0,
                    temperature=max(temperature, 0.01), top_p=top_p, use_cache=True,
                )
            input_length = inputs["input_ids"].shape[-1]
            return runtime.processor.batch_decode(output[:, input_length:], skip_special_tokens=True)
        except torch.cuda.OutOfMemoryError:
            if len(message_batches) == 1:
                raise
            torch.cuda.empty_cache()
            middle = len(message_batches) // 2
            return _generate_batch(message_batches[:middle], max_tokens=max_tokens, temperature=temperature, top_p=top_p) + _generate_batch(message_batches[middle:], max_tokens=max_tokens, temperature=temperature, top_p=top_p)


def _generate(messages: list[dict[str, Any]], *, max_tokens: int, temperature: float, top_p: float) -> str:
    return _generate_batch([messages], max_tokens=max_tokens, temperature=temperature, top_p=top_p)[0]


@app.post("/v1/chat/completions")
def chat_completions(payload: dict[str, Any], x_pipevision_service: str = Header(default="report")) -> dict[str, Any]:
    try:
        if isinstance(payload.get("batch"), list):
            requests = payload["batch"]
            texts = _generate_batch(
                [item.get("messages", []) for item in requests],
                max_tokens=max(int(item.get("max_tokens", 256)) for item in requests),
                temperature=float(requests[0].get("temperature", 0)), top_p=float(requests[0].get("top_p", 0.9)),
            )
            return {"object": "list", "items": [{"index": index, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"} for index, text in enumerate(texts)]}
        text = _generate(
            payload.get("messages", []),
            max_tokens=int(payload.get("max_tokens", 256)),
            temperature=float(payload.get("temperature", 0)),
            top_p=float(payload.get("top_p", 0.9)),
        )
        return {"id": f"native-{int(time.time()*1000)}", "object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]}
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Generation failed: {type(exc).__name__}: {exc}") from exc


@app.post("/v1/vision")
async def vision(
    prompt: str = Form(...),
    image: UploadFile | None = File(default=None),
    images: list[UploadFile] | None = File(default=None),
    model_name: str = Form("Qwen3.5-2B"),
    max_tokens: int = Form(512),
    temperature: float = Form(0.0),
) -> dict[str, Any]:
    try:
        uploads = list(images or ([] if image is None else [image]))
        if not uploads:
            text = await asyncio.to_thread(_generate, [{"role": "user", "content": [{"type": "text", "text": prompt}]}], max_tokens=max_tokens, temperature=temperature, top_p=0.9)
            return {"object": "vision.response", "model": model_name, "content": text}
        frames = [Image.open(io.BytesIO(await upload.read())).convert("RGB") for upload in uploads]
        conversations = [[{"role": "user", "content": [{"type": "image", "image": frame}, {"type": "text", "text": prompt}]}] for frame in frames]
        texts = await asyncio.to_thread(_generate_batch, conversations, max_tokens=max_tokens, temperature=temperature, top_p=0.9)
        if image is not None and not images and len(texts) == 1:
            return {"object": "vision.response", "model": model_name, "content": texts[0]}
        return {"object": "vision.batch", "model": model_name, "batch_size": len(texts), "items": [{"content": text} for text in texts]}
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Vision inference failed: {type(exc).__name__}: {exc}") from exc

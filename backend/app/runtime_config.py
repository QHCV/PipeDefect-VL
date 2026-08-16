from __future__ import annotations

import json
import re
import threading
from copy import deepcopy
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .classifier_contract import (
    CLASSIFIER_CONTRACT_HASH,
    CLASSIFIER_SYSTEM_PROMPT,
    CLASSIFIER_USER_PROMPT,
)
from .config import DEFAULT_PARAMETERS, clone_default_parameters, settings
from .models import JobParameters


DEFAULT_PROMPTS = {
    "classifier": """你是一名城市排水管道 CCTV 图像缺陷识别专家。观察单张管道内部检测图像，根据真实、明确且可复核的视觉证据，从给定的 17 类缺陷代码中选择全部适用标签。

判别原则：
1. 这是单张图像的多标签分类任务，同一张图像可能同时存在多个缺陷。
2. 只报告图像中明确可见的缺陷；不得根据可能原因、常见共现关系或上下文经验推测标签。
3. 每个输出标签都必须有独立、直接的视觉证据。
4. 严格区分接口错位、接口脱节、支管接入、材料侵入、障碍物和沉积物。
5. 不得将照明反光、阴影、水面反射、水花、漂浮气泡、镜头污渍、运动模糊、压缩伪影或局部过曝误判为缺陷。

结构性缺陷：
[0] AJ: Lateral Branch Connection，规则或半规则的侧向分支接口；不得把破洞、裂缝或异物误判为 AJ。
[2] BX: Pipe Deformation by Compression，局部凹陷、压扁或外压造成的通径变窄。
[4] CK: Joint Misalignment (Lateral)，相邻管节上下或左右偏移形成台阶，不是轴向分离。
[6] CR: Foreign Object Penetrating Pipe，外物具有从管壁穿入管腔的直接证据。
[7] FS: Pipe Wall Corrosion/Spalling，管壁粗糙、坑蚀、片状剥离、掉块或腐蚀。
[10] PL: Pipe Fracture/Crack，线状裂纹、开裂、断裂纹或破损缝隙。
[11] QF: Joint Misalignment (Longitudinal)，管节沿轴向前后错开、拉开或分离。
[13] SL: Infiltration，外部液体从裂缝、接口或管壁进入，可见水流、水痕或渗出点。
[14] TJ: Joint Disconnection，接口明显断开、脱离或形成较大环向缝隙。

功能性缺陷：
[1] BJ: Deformed Pipe (Ovality)，整体截面明显椭圆化或失圆。
[9] JG: Pipe Wall Deposits，沉积、结垢或附着层主要位于管壁表面。
[16] ZW: Internal Obstruction，管腔内阻挡水流或视线的杂物、突出物或堵塞体。
[5] CQ: Test Sealant Residue，检测或修复后附着于接口或管壁的胶状、块状或环状密封材料。
[8] FZ: Surface Debris/FOG Accumulation，表面漂浮或附着的杂物、油脂或 FOG 堆积。
[15] TL: Joint Material Ingress，接口处密封圈、垫圈、砂浆或连接材料进入管腔。
[12] SG: Root Intrusion，根须或细长纤维状植物根系从接口、裂缝或管壁进入。
[3] CJ: Siltation/Sediment Deposits，管底或低洼区域的泥沙、淤泥或沉积层。""",
    "distance": """You are a precision reader for burned-in crawler telemetry in CCTV pipe-inspection frames. Inspect the overlay character by character and extract only the crawler distance or chainage that is visibly printed in the image.

Accept labels such as Distance, Dist, Meter, Metre, chainage, or stationing when they clearly identify crawler position. Preserve the decimal point and unit. Ignore timestamps, pipe dimensions, defect codes, dates, frame counters, ratings, and measurements that describe the pipe rather than crawler position. Never use the defect location, neighboring frames, expected pipe length, or common formatting to guess an unreadable digit. If any essential digit or the decimal point is ambiguous, report that the distance was not detected.""",
    "event_description": "Act as an evidence-grounded CCTV pipe inspection report agent. Describe only details directly visible in the supplied representative frames and keep the wording concise, neutral, and auditable for an engineering reviewer.",
}

DEFAULT_PROMPT_PROTOCOLS = {
    "classifier": "The immutable class order is AJ, BJ, BX, CJ, CK, CQ, CR, FS, FZ, JG, PL, QF, SG, SL, TJ, TL, ZW. Return all 17 independent sigmoid probabilities in this exact order. Never use softmax or top-1 classification.",
    "distance": (
        "Return exactly one JSON object with keys detected, raw_text, distance_m, unit, and confidence. "
        "detected must be false when the overlay is absent, cropped, occluded, or not fully readable; then distance_m and unit must be null and confidence must reflect uncertainty. "
        "When detected is true, distance_m must be a finite non-negative value normalized to metres, unit must be m, raw_text must preserve the visible source text, and confidence must be between 0 and 1. Do not add Markdown or explanatory text."
    ),
    "event_description": (
        "Expected class: {label_code} - {label_name}. Return JSON with description and visual_evidence. "
        "Do not infer severity, cause, regulatory grade, or physical location."
    ),
}

# Classification is a trained input contract, not an operator-tunable prompt.
# Assigning it here also migrates installations that saved an earlier editable
# classifier instruction without rewriting unrelated preferences.
DEFAULT_PROMPTS["classifier"] = CLASSIFIER_SYSTEM_PROMPT
DEFAULT_PROMPTS["distance"] = (
    "Read the burned-in crawler distance visible in this image. Return only the "
    "distance formatted as XX.XX m. If every required digit or the decimal point "
    "is not clearly visible, return UNKNOWN."
)
DEFAULT_PROMPTS["event_description"] = (
    "Describe only visual evidence directly visible in the supplied CCTV frames. "
    "Use concise, neutral engineering language. Do not invent an object, material, "
    "mechanism, location, cause, severity, regulation, repair action, or certainty "
    "that is not directly supported by the pixels. If evidence is insufficient, "
    "return empty description and visual_evidence strings."
)
DEFAULT_PROMPT_PROTOCOLS["classifier"] = CLASSIFIER_USER_PROMPT
DEFAULT_PROMPT_PROTOCOLS["distance"] = (
    "Output exactly one line: XX.XX m or UNKNOWN. Do not output JSON, Markdown, "
    "explanations, alternative values, or inferred digits."
)
DEFAULT_PROMPT_PROTOCOLS["event_description"] = (
    "Expected class: {label_code} - {label_name}. Return exactly one JSON object "
    "with string fields description and visual_evidence. Do not infer severity, "
    "cause, material, regulatory grade, repair action, or physical location."
)

LEGACY_DEFAULT_PROMPTS = {
    "classifier": "Classify the visible CCTV pipe defects using the trained multi-label task.",
    "distance": "Read only the burned-in crawler distance or chainage text that is directly visible in this CCTV frame.",
    "event_description": "Describe only the directly visible evidence for the detected CCTV pipe defect.",
}

DEFAULT_PERFORMANCE = {
    "classifier_batch_size": 4,
    "distance_batch_size": 4,
    "preprocessing_workers": 4,
    "prefetch_batches": 2,
    "automatic_oom_backoff": True,
    "connection_retry_attempts": 4,
}

DEFAULT_REPORTING = {
    "language": "en",
    "title": "CCTV Pipe Defect Analysis",
    "event_order": "review_priority",
    "representative_frames": 3,
    "auto_export": True,
    "sections": {
        "metadata": True,
        "pipe_map": True,
        "event_summary": True,
        "event_details": True,
        "operator_notes": True,
        "parameters": True,
        "model_provenance": True,
        "warnings": True,
        "limitations": True,
    },
}

DEFAULT_SELF_TEST_PROMPTS = {
    "classifier": "Verify that the locked classifier contract returns exactly 17 finite independent sigmoid probabilities in canonical label order.",
    "report": 'Return exactly one JSON object: {"status":"ok"}.',
    "distance": "Read the visible crawler distance. Return only XX.XX m or UNKNOWN.",
}


def compose_prompt(name: str, editable: str | None = None, protocol: str | None = None, **variables: str) -> str:
    instruction = (editable or DEFAULT_PROMPTS[name]).strip()
    locked = (protocol or DEFAULT_PROMPT_PROTOCOLS[name]).strip()
    for key, value in variables.items():
        locked = locked.replace("{" + key + "}", value)
    return f"{instruction}\n\n{locked}".strip()


class RuntimeConfig:
    """Small, server-side JSON store for operator-editable application settings."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()

    @staticmethod
    def defaults() -> dict[str, Any]:
        native_url = "http://127.0.0.1:8001"
        return {
            "config_revision": 1,
            "services": {
                "classifier": {"url": settings.classifier_api_url or native_url, "model": settings.classifier_model, "token": settings.classifier_api_token, "enabled": False, "provider": "native", "base_model_path": str(settings.base_model_dir), "adapter_path": str(settings.classifier_root / "checkpoint-8460")},
                "report": {"url": settings.report_api_url or native_url, "model": settings.report_model, "token": settings.report_api_token, "enabled": False, "provider": "native", "base_model_path": str(settings.base_model_dir), "adapter_path": ""},
                "distance": {"url": settings.distance_api_url or native_url, "model": settings.distance_model, "token": settings.distance_api_token, "enabled": False, "provider": "native", "base_model_path": str(settings.base_model_dir), "adapter_path": ""},
            },
            "branding": {"app_name": "PipeDefect-VL", "logo_data_url": None, "version": "1.0.8"},
            "appearance": {"theme": "dark", "accent": "cyan", "reduce_motion": False, "language": "en", "font_scale": 1.0},
            "analysis_parameters": clone_default_parameters(),
            "performance": deepcopy(DEFAULT_PERFORMANCE),
            "prompts": deepcopy(DEFAULT_PROMPTS),
            "prompt_protocols": deepcopy(DEFAULT_PROMPT_PROTOCOLS),
            "self_test_prompts": deepcopy(DEFAULT_SELF_TEST_PROMPTS),
            "reporting": deepcopy(DEFAULT_REPORTING),
            "review_experience": {"clip_padding_s": 2.0, "default_playback_rate": 1.0},
        }

    def read(self) -> dict[str, Any]:
        with self._lock:
            current = self.defaults()
            if self.path.exists():
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                for section in ("services", "branding", "appearance", "analysis_parameters", "performance", "prompts", "prompt_protocols", "self_test_prompts", "reporting", "review_experience"):
                    for key, value in saved.get(section, {}).items():
                        if section in {"services", "reporting", "analysis_parameters"} and isinstance(value, dict) and isinstance(current[section].get(key), dict):
                            current[section].setdefault(key, {}).update(value)
                        else:
                            current[section][key] = value
                current["config_revision"] = max(1, int(saved.get("config_revision", 1)))
                for name, legacy in LEGACY_DEFAULT_PROMPTS.items():
                    if current["prompts"].get(name) == legacy:
                        current["prompts"][name] = DEFAULT_PROMPTS[name]
            if current["branding"].get("app_name") in {"PipeVision", "PipeVision Inspector", "PipeScope AI"}:
                current["branding"]["app_name"] = "PipeDefect-VL"
            current["branding"]["version"] = "1.0.8"
            distance_defaults = current["analysis_parameters"].setdefault("distance_vlm", {})
            legacy_variants = {"enhanced_full", "edge_bottom", "edge_top"}
            configured_variants = set(distance_defaults.get("image_variants") or [])
            if not configured_variants or configured_variants <= ({"original"} | legacy_variants):
                distance_defaults["image_variants"] = ["original", "subtitle_roi", "clahe", "sharpen_upscale"]
            current["prompts"]["classifier"] = CLASSIFIER_SYSTEM_PROMPT
            current["prompt_protocols"]["classifier"] = CLASSIFIER_USER_PROMPT
            if "precision reader for burned-in crawler telemetry" in str(current["prompts"].get("distance", "")):
                current["prompts"]["distance"] = DEFAULT_PROMPTS["distance"]
            if "Return exactly one JSON object with keys detected" in str(current["prompt_protocols"].get("distance", "")):
                current["prompt_protocols"]["distance"] = DEFAULT_PROMPT_PROTOCOLS["distance"]
            if str(current["prompts"].get("event_description", "")).startswith("Act as an evidence-grounded CCTV"):
                current["prompts"]["event_description"] = DEFAULT_PROMPTS["event_description"]
            if "Return JSON with description and visual_evidence" in str(current["prompt_protocols"].get("event_description", "")):
                current["prompt_protocols"]["event_description"] = DEFAULT_PROMPT_PROTOCOLS["event_description"]
            return current

    def public(self) -> dict[str, Any]:
        value = self.read()
        value["analysis_parameters"].pop("generation", None)
        value["performance"].pop("report_batch_size", None)
        value["prompts"].pop("event_description", None)
        value["prompt_protocols"].pop("event_description", None)
        value["reporting"].pop("agent", None)
        for service in value["services"].values():
            service["token_configured"] = bool(service.pop("token", ""))
        value["classifier_contract"] = {
            "hash": CLASSIFIER_CONTRACT_HASH,
            "locked": True,
            "system_prompt": CLASSIFIER_SYSTEM_PROMPT,
            "user_prompt": CLASSIFIER_USER_PROMPT,
        }
        return value

    def service(self, name: str) -> dict[str, str]:
        return deepcopy(self.read()["services"][name])

    def effective_prompt(self, name: str, **variables: str) -> str:
        current = self.read()
        return compose_prompt(name, current["prompts"][name], current["prompt_protocols"][name], **variables)

    def analysis_defaults(self) -> dict[str, Any]:
        current = self.read()
        analysis_parameters = deepcopy(current["analysis_parameters"])
        analysis_parameters.pop("generation", None)
        performance = deepcopy(current["performance"])
        performance.pop("report_batch_size", None)
        prompts = {name: deepcopy(current["prompts"][name]) for name in ("classifier", "distance")}
        protocols = {name: deepcopy(current["prompt_protocols"][name]) for name in ("classifier", "distance")}
        reporting = deepcopy(current["reporting"])
        reporting.pop("agent", None)
        return {
            **analysis_parameters,
            "config_revision": current["config_revision"],
            "performance": performance,
            "prompts": prompts,
            "prompt_protocols": protocols,
            "prompt_hashes": {
                name: CLASSIFIER_CONTRACT_HASH if name == "classifier" else __import__("hashlib").sha256(self.effective_prompt(name).encode("utf-8")).hexdigest()
                for name in ("classifier", "distance")
            },
            "classifier_contract_hash": CLASSIFIER_CONTRACT_HASH,
            "reporting": reporting,
            "review_experience": deepcopy(current["review_experience"]),
        }

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.read()
            analysis_changed = False
            for name, draft in payload.get("services", {}).items():
                if name not in current["services"]:
                    raise ValueError(f"Unknown service: {name}")
                url = str(draft.get("url", current["services"][name]["url"])).strip().rstrip("/")
                if url and urlparse(url).scheme not in {"http", "https"}:
                    raise ValueError(f"{name} URL must start with http:// or https://")
                model = str(draft.get("model", current["services"][name]["model"])).strip()
                if not model:
                    raise ValueError(f"{name} model is required")
                provider = str(draft.get("provider", current["services"][name].get("provider", "native")))
                if provider not in {"native", "external"}:
                    raise ValueError(f"Unsupported provider for {name}")
                current["services"][name].update({
                    "url": url, "model": model, "provider": provider,
                    "enabled": bool(draft.get("enabled", current["services"][name].get("enabled", False))),
                    "base_model_path": str(draft.get("base_model_path", current["services"][name].get("base_model_path", ""))).strip(),
                    "adapter_path": str(draft.get("adapter_path", current["services"][name].get("adapter_path", ""))).strip(),
                })
                if draft.get("clear_token"):
                    current["services"][name]["token"] = ""
                elif draft.get("token"):
                    current["services"][name]["token"] = str(draft["token"])

            branding = payload.get("branding", {})
            if branding:
                app_name = str(branding.get("app_name", current["branding"]["app_name"])).strip()
                if not 2 <= len(app_name) <= 40:
                    raise ValueError("Application name must be 2 to 40 characters")
                logo = branding.get("logo_data_url", current["branding"].get("logo_data_url"))
                if logo is not None:
                    if not isinstance(logo, str) or not logo.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")):
                        raise ValueError("Logo must be a PNG, JPEG, or WebP image")
                    if len(logo) > 700_000:
                        raise ValueError("Logo must be smaller than 500 KB")
                current["branding"].update({"app_name": app_name, "logo_data_url": logo, "version": "1.0.8"})

            appearance = payload.get("appearance", {})
            if appearance:
                theme = appearance.get("theme", current["appearance"]["theme"])
                accent = appearance.get("accent", current["appearance"]["accent"])
                language = appearance.get("language", current["appearance"].get("language", "en"))
                if theme not in {"dark", "eye-care", "high-contrast", "light"}:
                    raise ValueError("Unsupported interface theme")
                if accent not in {"cyan", "teal", "amber", "violet"}:
                    raise ValueError("Unsupported accent color")
                if language not in {"en", "zh"}:
                    raise ValueError("Unsupported interface language")
                font_scale = float(appearance.get("font_scale", current["appearance"].get("font_scale", 1.1)))
                if font_scale not in {0.9, 1.0, 1.1, 1.2}:
                    raise ValueError("Unsupported font scale")
                current["appearance"].update({"theme": theme, "accent": accent, "reduce_motion": bool(appearance.get("reduce_motion", False)), "language": language, "font_scale": font_scale})

            analysis_parameters = payload.get("analysis_parameters")
            if analysis_parameters is not None:
                candidate = clone_default_parameters()
                candidate.update(deepcopy(analysis_parameters))
                validated_model = JobParameters(**candidate)
                validated_parameters = validated_model.model_dump()
                validated_parameters = {key: validated_parameters[key] for key in DEFAULT_PARAMETERS}
                analysis_changed = analysis_changed or validated_parameters != current["analysis_parameters"]
                current["analysis_parameters"] = validated_parameters
                current["performance"]["classifier_batch_size"] = validated_parameters["batch_size"]

            performance = payload.get("performance", {})
            if performance:
                validated = {key: value for key, value in current["performance"].items() if key != "report_batch_size"}
                for key, lower, upper in (
                    ("classifier_batch_size", 1, 16), ("distance_batch_size", 1, 16),
                    ("preprocessing_workers", 1, 16),
                    ("prefetch_batches", 1, 8),
                    ("connection_retry_attempts", 1, 8),
                ):
                    if key in performance:
                        value = int(performance[key])
                        if not lower <= value <= upper:
                            raise ValueError(f"{key} must be between {lower} and {upper}")
                        validated[key] = value
                if "automatic_oom_backoff" in performance:
                    validated["automatic_oom_backoff"] = bool(performance["automatic_oom_backoff"])
                analysis_changed = analysis_changed or validated != current["performance"]
                current["performance"] = validated

            prompts = payload.get("prompts", {})
            if prompts:
                validated_prompts = deepcopy(current["prompts"])
                for name, value in prompts.items():
                    if name not in DEFAULT_PROMPTS:
                        raise ValueError(f"Unknown prompt: {name}")
                    if name == "classifier":
                        if str(value) != CLASSIFIER_SYSTEM_PROMPT:
                            raise ValueError("Classifier prompt is a locked training contract and cannot be edited")
                        validated_prompts[name] = CLASSIFIER_SYSTEM_PROMPT
                        continue
                    text = str(value).strip()
                    if not 20 <= len(text) <= 4000:
                        raise ValueError(f"{name} prompt must be 20 to 4000 characters")
                    if re.search(r"({[%#]|[%#]})|(__|eval\(|exec\()", text, re.I):
                        raise ValueError(f"{name} prompt contains a forbidden template expression")
                    validated_prompts[name] = text
                analysis_changed = analysis_changed or validated_prompts != current["prompts"]
                current["prompts"] = validated_prompts

            protocols = payload.get("prompt_protocols", {})
            if protocols:
                validated_protocols = deepcopy(current["prompt_protocols"])
                required = {
                    "classifier": ("<image>", "CCTV", "全部可见缺陷"),
                    "distance": ("XX.XX m", "UNKNOWN"),
                    "event_description": ("{label_code}", "{label_name}", "description", "visual_evidence", "severity"),
                }
                for name, value in protocols.items():
                    if name not in DEFAULT_PROMPT_PROTOCOLS:
                        raise ValueError(f"Unknown prompt protocol: {name}")
                    if name == "classifier":
                        if str(value) != CLASSIFIER_USER_PROMPT:
                            raise ValueError("Classifier user prompt is a locked training contract and cannot be edited")
                        validated_protocols[name] = CLASSIFIER_USER_PROMPT
                        continue
                    text = str(value).strip()
                    if not 40 <= len(text) <= 4000:
                        raise ValueError(f"{name} protocol must be 40 to 4000 characters")
                    missing = [token for token in required[name] if token.lower() not in text.lower()]
                    if missing:
                        raise ValueError(f"{name} protocol is missing required terms: {', '.join(missing)}")
                    if re.search(r"({[%#]|[%#]})|(__|eval\(|exec\()", text, re.I):
                        raise ValueError(f"{name} protocol contains a forbidden template expression")
                    validated_protocols[name] = text
                analysis_changed = analysis_changed or validated_protocols != current["prompt_protocols"]
                current["prompt_protocols"] = validated_protocols

            self_test_prompts = payload.get("self_test_prompts", {})
            if self_test_prompts:
                validated_self_tests = deepcopy(current["self_test_prompts"])
                required = {"classifier": ("17", "probabil"), "report": ("status", "ok"), "distance": ("XX.XX m", "UNKNOWN")}
                for name, value in self_test_prompts.items():
                    if name not in DEFAULT_SELF_TEST_PROMPTS:
                        raise ValueError(f"Unknown self-test prompt: {name}")
                    text = str(value).strip()
                    if not 20 <= len(text) <= 1000:
                        raise ValueError(f"{name} self-test prompt must be 20 to 1000 characters")
                    if re.search(r"({[%#]|[%#]})|(__|eval\(|exec\()", text, re.I):
                        raise ValueError(f"{name} self-test prompt contains a forbidden template expression")
                    missing = [token for token in required[name] if token.lower() not in text.lower()]
                    if missing:
                        raise ValueError(f"{name} self-test prompt is missing required contract terms: {', '.join(missing)}")
                    validated_self_tests[name] = text
                current["self_test_prompts"] = validated_self_tests

            reporting = payload.get("reporting", {})
            if reporting:
                validated_reporting = deepcopy(current["reporting"])
                language = reporting.get("language", validated_reporting["language"])
                event_order = reporting.get("event_order", validated_reporting["event_order"])
                if language not in {"en", "zh", "bilingual"}:
                    raise ValueError("Unsupported report language")
                if event_order not in {"review_priority", "time", "distance", "probability"}:
                    raise ValueError("Unsupported report event order")
                title = str(reporting.get("title", validated_reporting["title"])).strip()
                if not 3 <= len(title) <= 120:
                    raise ValueError("Report title must be 3 to 120 characters")
                frame_count = int(reporting.get("representative_frames", validated_reporting["representative_frames"]))
                if not 1 <= frame_count <= 3:
                    raise ValueError("Report representative frames must be 1 to 3")
                validated_reporting.update({"language": language, "event_order": event_order, "title": title, "representative_frames": frame_count, "auto_export": bool(reporting.get("auto_export", True))})
                validated_reporting.pop("agent", None)
                if "sections" in reporting:
                    for name, enabled in reporting["sections"].items():
                        if name not in validated_reporting["sections"]:
                            raise ValueError(f"Unknown report section: {name}")
                        validated_reporting["sections"][name] = bool(enabled)
                analysis_changed = analysis_changed or validated_reporting != current["reporting"]
                current["reporting"] = validated_reporting

            review = payload.get("review_experience", {})
            if review:
                padding = float(review.get("clip_padding_s", current["review_experience"]["clip_padding_s"]))
                rate = float(review.get("default_playback_rate", current["review_experience"]["default_playback_rate"]))
                if not 0 <= padding <= 10:
                    raise ValueError("Review clip padding must be between 0 and 10 seconds")
                if rate not in {0.5, 1.0, 2.0}:
                    raise ValueError("Unsupported review playback rate")
                next_review = {"clip_padding_s": padding, "default_playback_rate": rate}
                analysis_changed = analysis_changed or next_review != current["review_experience"]
                current["review_experience"] = next_review

            if analysis_changed:
                current["config_revision"] = int(current.get("config_revision", 1)) + 1

            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(current, indent=2), encoding="utf-8")
            temporary.replace(self.path)
            return self.public()

    def reset_prompts(self, names: list[str] | None = None) -> dict[str, Any]:
        selected = names or list(DEFAULT_PROMPTS)
        unknown = sorted(set(selected) - set(DEFAULT_PROMPTS))
        if unknown:
            raise ValueError(f"Unknown prompts: {', '.join(unknown)}")
        current = self.read()
        for name in selected:
            current["prompts"][name] = DEFAULT_PROMPTS[name]
            current["prompt_protocols"][name] = DEFAULT_PROMPT_PROTOCOLS[name]
        current["config_revision"] = int(current.get("config_revision", 1)) + 1
        return self.update(current)


runtime_config = RuntimeConfig(settings.data_dir / "runtime-settings.json")

from __future__ import annotations

from app.classifier_contract import (
    CLASSIFIER_CONTRACT_HASH,
    CLASSIFIER_SYSTEM_PROMPT,
    CLASSIFIER_USER_PROMPT,
    classifier_messages,
)
from app.inference import _normalize_distance_result
from app.parameter_usage import build_parameter_usage


def test_classifier_contract_is_exact_and_hash_is_stable() -> None:
    marker = object()
    messages = classifier_messages(marker)
    assert [message["role"] for message in messages] == ["system", "user"]
    assert messages[0]["content"] == CLASSIFIER_SYSTEM_PROMPT
    assert CLASSIFIER_USER_PROMPT == "<image>\n请判断该城市排水管道 CCTV 图像中存在的全部可见缺陷。"
    assert messages[1]["content"][0] == {"type": "image", "image": marker}
    assert messages[1]["content"][1]["text"] == CLASSIFIER_USER_PROMPT.removeprefix("<image>\n")
    assert len(CLASSIFIER_CONTRACT_HASH) == 64


def test_plain_distance_contract_is_fail_closed() -> None:
    detected = _normalize_distance_result("5.3 m", "meters", "")
    assert detected["distance_m"] == 5.3
    assert detected["parse_path"] == "plain_distance"
    unknown = _normalize_distance_result("UNKNOWN", "meters", "")
    assert unknown["detected"] is False
    assert unknown["distance_m"] is None


def test_parameter_usage_covers_every_leaf() -> None:
    parameters = {"sampling_fps": 2.0, "distance_vlm": {"ocr_device": "gpu:0"}, "reporting": {"language": "en"}}
    usage = build_parameter_usage(parameters)
    assert {item["path"] for item in usage} == {"sampling_fps", "distance_vlm.ocr_device", "reporting.language"}
    assert next(item for item in usage if item["path"] == "distance_vlm.ocr_device")["stage"] == "distance_extraction"

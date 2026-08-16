from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.ocr import PaddleDistanceOcr  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the fail-closed Distance OCR regression check.")
    parser.add_argument("image", type=Path)
    parser.add_argument("--device", choices=("gpu:0", "cpu"), default="gpu:0")
    args = parser.parse_args()
    parameters = {
        "distance_vlm": {
            "ocr_device": args.device,
            "ocr_model": "PP-OCRv6_medium",
            "ocr_timeout_s": 180,
            "cpu_fallback": False,
            "profile": "meters",
            "custom_regex": "",
            "ocr_min_confidence": 0.60,
            "consensus_tolerance_m": 0.20,
            "image_variants": ["original", "subtitle_roi", "clahe", "sharpen_upscale"],
        }
    }
    result = PaddleDistanceOcr().read(args.image.resolve(), parameters)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("accepted") and abs(float(result["distance_m"]) - 5.3) <= 0.01 else 1


if __name__ == "__main__":
    raise SystemExit(main())

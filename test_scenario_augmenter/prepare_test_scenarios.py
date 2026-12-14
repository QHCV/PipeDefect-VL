#!/usr/bin/env python3
"""Generate reproducible low-light, defocus-blur, and occlusion test sets."""
from __future__ import annotations

import argparse
import json
import math
import random
import re
from contextlib import ExitStack
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

SCENARIOS = ("low_illumination", "defocus_blur", "partial_occlusion")
SETTINGS = {
    "low_illumination": (0.30, 0.72),
    "defocus_blur": 5.0,
    "partial_occlusion": ((0.42, 0.58), (0.35, 0.50), (205, 240)),
}


def resolve_image(reference: str, image_root: Path) -> Path:
    """Resolve an image path, including absolute paths from another machine."""
    path = Path(reference)
    candidates = [path, image_root / path.name]
    parts = path.parts
    if "data" in parts:
        data_index = len(parts) - 1 - parts[::-1].index("data")
        candidates.insert(1, image_root.joinpath(*parts[data_index + 1 :]))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"Image not found: {reference!r}; image root: {image_root}")


def occlude(image: Image.Image, rng: random.Random, settings: tuple) -> Image.Image:
    width, height = image.size
    width_range, height_range, alpha_range = settings
    blob_w = max(12, int(width * rng.uniform(*width_range)))
    blob_h = max(12, int(height * rng.uniform(*height_range)))
    x0 = int(rng.random() * max(1, width - blob_w))
    y0 = int(rng.random() * max(1, height - blob_h))
    points = []
    for i in range(32):
        angle = 2 * math.pi * i / 32
        radius = rng.uniform(0.82, 1.0)
        points.append((x0 + blob_w / 2 + blob_w * 0.52 * radius * math.cos(angle),
                       y0 + blob_h / 2 + blob_h * 0.52 * radius * math.sin(angle)))
    overlay = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(overlay)
    color = rng.choice(((74, 67, 56), (100, 96, 88), (125, 119, 107)))
    draw.polygon(points, fill=(*color, rng.randint(*alpha_range)))
    overlay = overlay.filter(ImageFilter.GaussianBlur(max(1, min(image.size) * 0.018)))
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def transform(image: Image.Image, scenario: str, seed: int) -> Image.Image:
    settings = SETTINGS
    if scenario == "low_illumination":
        brightness, contrast = settings["low_illumination"]
        return ImageEnhance.Contrast(ImageEnhance.Brightness(image).enhance(brightness)).enhance(contrast)
    if scenario == "defocus_blur":
        radius = settings["defocus_blur"] * min(image.size) / 480
        return image.filter(ImageFilter.GaussianBlur(radius))
    return occlude(image, random.Random(seed), settings["partial_occlusion"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-jsonl", type=Path, required=True, help="Original test-set JSONL")
    parser.add_argument("--image-root", type=Path, required=True, help="Root directory containing source images")
    parser.add_argument("--output-dir", type=Path, required=True, help="New output directory")
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--limit", type=int, help="Optional number of records for a preview run")
    parser.add_argument("--jpeg-quality", type=int, default=95)
    args = parser.parse_args()
    if not args.test_jsonl.is_file():
        raise FileNotFoundError(args.test_jsonl)
    if not args.image_root.is_dir():
        raise NotADirectoryError(args.image_root)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be a positive integer")
    if not 1 <= args.jpeg_quality <= 100:
        parser.error("--jpeg-quality must be between 1 and 100")
    if args.output_dir.resolve() == args.image_root.resolve():
        parser.error("Output directory must differ from source image root")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    scenario_names = [name for name in SCENARIOS]
    with ExitStack() as stack:
        outputs = {}
        counts = {name: 0 for name in scenario_names}
        for name in scenario_names:
            (args.output_dir / name / "images").mkdir(parents=True, exist_ok=True)
            outputs[name] = stack.enter_context((args.output_dir / name / "seq_cls_test.jsonl").open("w", encoding="utf-8", newline="\n"))
        with args.test_jsonl.open("r", encoding="utf-8") as source:
            processed = 0
            for line_no, line in enumerate(source, 1):
                if not line.strip():
                    continue
                row = json.loads(line)
                if not isinstance(row, dict) or not isinstance(row.get("images"), list) or len(row["images"]) != 1 or not isinstance(row["images"][0], str):
                    raise ValueError(f"Line {line_no}: expected one image path in the 'images' list")
                source_path = resolve_image(row["images"][0], args.image_root)
                with Image.open(source_path) as opened:
                    original = opened.convert("RGB")
                for scenario in SCENARIOS:
                    name = scenario
                    variant = transform(original, scenario, args.seed + processed)
                    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", source_path.stem)[:80]
                    filename = f"{processed:06d}_{safe_stem}.jpg"
                    relative = Path(name) / "images" / filename
                    variant.save(args.output_dir / relative, "JPEG", quality=args.jpeg_quality, optimize=True)
                    output_row = dict(row)
                    output_row["images"] = [relative.as_posix()]
                    outputs[name].write(json.dumps(output_row, ensure_ascii=False) + "\n")
                    counts[name] += 1
                processed += 1
                if args.limit is not None and processed >= args.limit:
                    break
                if processed % 500 == 0:
                    print(f"Processed {processed} records", flush=True)
    if not processed:
        raise ValueError("The input JSONL contains no records")
    for name, count in counts.items():
        if count != processed:
            raise RuntimeError(f"{name}: wrote {count} rows; expected {processed}")
        print(f"{name}: {count} images")
    print(f"Output: {args.output_dir.resolve()}")
    print("For evaluation, set ROOT_IMAGE_DIR to the output directory.")


if __name__ == "__main__":
    main()


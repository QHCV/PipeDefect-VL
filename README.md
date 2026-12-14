# PipeDefect-VL

This repository provides the model checkpoint and test-scenario augmentation script accompanying the PipeDefect-VL study.

## Contents

- `model/` — Qwen3.5-2B LoRA fine-tuning checkpoint. See [`model/README.md`](model/README.md) for download and setup details.
- `test_scenario_augmenter/` — creates low-illumination, defocus-blur, and partial-occlusion test images while preserving the source labels.

## License and data

The CCTV dataset and base-model weights are not included. Confirm that you have permission to use or redistribute the adapter and follow the dataset and base-model terms.

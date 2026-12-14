# PipeDefect-VL Model Checkpoint

This directory provides the Qwen3.5-2B LoRA fine-tuning checkpoint used in the PipeDefect-VL study.

## Download

[Download `checkpoint_Qwen3.5-2B.zip` from Google Drive](https://drive.google.com/file/d/1bq006HlnJjCxJFEBvx-UHUu2qn3Pvi1Q/view?usp=sharing)

The archive contains the LoRA adapter and associated training checkpoint files. For inference, a compatible Qwen3.5-2B base model is also required; it is not included here and must be obtained and used according to its own license and terms.

## Configuration

The adapter configuration records LoRA rank 16 and alpha 32. The checkpoint also saves the classification-related modules. Use it with compatible Transformers and PEFT versions and the model-loading code provided by the project.

The base-model path recorded in the adapter configuration is specific to the original training environment; configure the actual local base-model path in your environment rather than relying on that path.

## License and use

The checkpoint does not include the base model or CCTV training data. Before downloading, using, or redistributing the adapter, ensure that the model and dataset terms permit the intended use.

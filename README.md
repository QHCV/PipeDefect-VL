# PipeDefect-VL

Private research software for CCTV pipe-defect analysis. The application combines a React operator workspace, a FastAPI job pipeline, a Qwen3.5 LoRA multi-label classifier, temporal event confirmation, OCR/VLM distance positioning, operator review, and PDF/XLSX/JSON exports.

> **Research status:** the associated paper is unpublished. This repository is private and no open-source license or redistribution permission is granted at this stage. It is not a regulatory grading tool.

## Repository contents

- `frontend/` — React, Vite, and TypeScript interface.
- `backend/` — FastAPI API, SQLite job state, video pipeline, review, and exports.
- `native_model_server/` — Windows Transformers + PEFT model API.
- `ocr_service/` — PP-OCR distance extraction worker.
- `deploy/` and `docker-compose.yml` — deployment templates.
- `scripts/` — essential Windows launch and smoke-test scripts.

Model weights, datasets, uploaded videos, extracted frames, databases, reports, logs, virtual environments, generated manuals, and local tunnel state are intentionally excluded.

## Requirements

- Windows 10/11 with PowerShell
- Python 3.11+
- Node.js 20+
- FFmpeg available on `PATH`
- NVIDIA CUDA environment for real model inference

Place model files outside version control and configure their local paths in the application Settings page. Copy `.env.example` to `.env` only when environment overrides are required; never commit `.env`.

## Quick start

First run:

```bat
START-WEB-APP.cmd -Install
```

Later runs:

```bat
START-WEB-APP.cmd
```

Open `http://localhost:5173`. To run without a public zrok share:

```powershell
.\scripts\start-dev.ps1 -NoZrok
```

Install the optional native inference workers once:

```powershell
.\scripts\start-native-model-server.ps1 -Install
.\scripts\start-ocr-service.ps1 -Install
```

## Verification

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest tests
Pop-Location
npm run test --prefix frontend
npm run lint --prefix frontend
npm run build --prefix frontend
```

## Data and model policy

The fixed 17-class mapping is stored in `backend/app/label_mapping.json`. Classification uses independent sigmoid probabilities and time-based confirmation; distance does not participate in defect merging. Operator-approved results remain authoritative.

Do not commit CCTV footage, client metadata, API tokens, model checkpoints, or generated reports. Review `git status` before every push.

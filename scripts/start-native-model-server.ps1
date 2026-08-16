param(
    [switch]$Install,
    [int]$Port = 8001,
    [string]$TorchIndexUrl = 'https://download.pytorch.org/whl/cu128'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root 'native_model_server\.venv'
$python = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $venv)) {
    python -m venv $venv
    $Install = $true
}
if ($Install) {
    & $python -m pip install --upgrade pip
    & $python -m pip install torch torchvision --index-url $TorchIndexUrl
    & $python -m pip install -r (Join-Path $root 'native_model_server\requirements.txt')
}

& $python -c 'import torch, transformers, peft, fastapi' 2>$null
if ($LASTEXITCODE -ne 0) {
    throw 'Native model dependencies are missing. Run .\scripts\start-native-model-server.ps1 -Install once.'
}

& $python -c 'import torch, sys; print(torch.__version__, torch.cuda.is_available()); sys.exit(0 if torch.cuda.is_available() else 2)'
if ($LASTEXITCODE -ne 0) {
    throw "CUDA is not available in the native model environment. Reinstall with a compatible Torch index, for example: .\scripts\start-native-model-server.ps1 -Install -TorchIndexUrl '$TorchIndexUrl'"
}

Write-Host "Starting PipeDefect-VL Native Model Service on http://127.0.0.1:$Port" -ForegroundColor Green
Write-Host 'Models remain unloaded until you click Enable Model in the Web APP.'
& $python -m uvicorn native_model_server.app:app --host 0.0.0.0 --port $Port --workers 1 --app-dir $root

param(
    [switch]$Install,
    [int]$Port = 8002,
    [string]$PaddleIndexUrl = 'https://www.paddlepaddle.org.cn/packages/stable/cu129/'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root 'ocr_service\.venv'
$python = Join-Path $venv 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $venv)) {
    python -m venv $venv
    $Install = $true
}
if ($Install) {
    & $python -m pip install --upgrade pip
    & $python -m pip install paddlepaddle-gpu==3.3.0 -i $PaddleIndexUrl
    & $python -m pip install -r (Join-Path $root 'ocr_service\requirements.txt')
}

& $python -c "import paddle; paddle.utils.run_check(); paddle.set_device('gpu:0'); assert float((paddle.to_tensor([2.0])*paddle.to_tensor([3.0])).numpy()[0]) == 6.0"
if ($LASTEXITCODE -ne 0) {
    throw 'PP-OCR GPU validation failed. Re-run with -Install and verify the CUDA 12.9 Paddle package supports this RTX 5080.'
}

$env:PIPEDEFECT_OCR_DEVICE = 'gpu:0'
Write-Host "Starting PP-OCRv6_medium GPU worker on http://127.0.0.1:$Port" -ForegroundColor Green
& $python -m uvicorn ocr_service.app:app --host 127.0.0.1 --port $Port --workers 1 --app-dir $root

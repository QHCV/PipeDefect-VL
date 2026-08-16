param(
    [switch]$Mock,
    [switch]$Install,
    [switch]$NoZrok
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$venv = Join-Path $backend '.venv'
$runtime = Join-Path $root '.runtime'
$instanceFile = Join-Path $runtime 'backend-instance.json'
$frontendInstanceFile = Join-Path $runtime 'frontend-instance.json'
$zrokInstanceFile = Join-Path $runtime 'zrok2-instance.json'
$publicUrlFile = Join-Path $runtime 'public-url.txt'
$zrok = $env:PIPESCOPE_ZROK2_PATH
if (-not $zrok) {
    $zrokCommand = Get-Command zrok2.exe -ErrorAction SilentlyContinue
    if ($zrokCommand) { $zrok = $zrokCommand.Source }
}
if (-not $zrok) {
    $userZrok = Join-Path $env:USERPROFILE 'bin\zrok2.exe'
    if (Test-Path -LiteralPath $userZrok) { $zrok = $userZrok }
}
$expectedVersion = '1.0.8'
$expectedContract = 7

function Stop-ManagedProcessTree([int]$ProcessId) {
    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$ProcessId" -ErrorAction SilentlyContinue)
    foreach ($child in $children) { Stop-ManagedProcessTree -ProcessId $child.ProcessId }
    Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
}

function Test-ProcessDescendant([int]$ProcessId, [int]$AncestorId) {
    $currentId = $ProcessId
    for ($depth = 0; $depth -lt 12 -and $currentId -gt 0; $depth++) {
        if ($currentId -eq $AncestorId) { return $true }
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$currentId" -ErrorAction SilentlyContinue
        if (-not $process) { return $false }
        $currentId = [int]$process.ParentProcessId
    }
    return $false
}

function Invoke-Zrok2([string[]]$Arguments, [switch]$AllowFailure) {
    $previousPreference = $ErrorActionPreference
    try {
        # zrok2 writes informational messages to stderr. Windows PowerShell
        # turns native stderr into ErrorRecord objects when Stop is active,
        # so success must be determined from the native process exit code.
        $ErrorActionPreference = 'Continue'
        $output = @(& $script:zrok @Arguments 2>$null)
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($exitCode -ne 0 -and -not $AllowFailure) {
        throw "zrok2 $($Arguments -join ' ') failed with exit code $exitCode."
    }
    return [pscustomobject]@{
        ExitCode = $exitCode
        Output = ($output -join [Environment]::NewLine)
    }
}

if (-not (Test-Path $venv)) {
    Write-Host 'Creating the Python virtual environment...'
    python -m venv $venv
    $Install = $true
}

$python = Join-Path $venv 'Scripts\python.exe'

if ($Install) {
    Write-Host 'Installing backend dependencies. PaddleOCR may take several minutes...'
    & $python -m pip install -r (Join-Path $backend 'requirements.txt')
    & $python -m pip install -r (Join-Path $backend 'requirements-ocr.txt')
}

& $python -c 'import fastapi, uvicorn, cv2, openpyxl, reportlab' 2>$null
if ($LASTEXITCODE -ne 0) {
    throw 'Backend dependencies are missing. Run .\scripts\start-dev.ps1 -Install -Mock once.'
}

if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
    Write-Host 'Installing frontend dependencies...'
    npm install --prefix $frontend
}

New-Item -ItemType Directory -Path $runtime -Force | Out-Null
$backendOut = Join-Path $runtime 'backend.out.log'
$backendError = Join-Path $runtime 'backend.error.log'
Remove-Item -LiteralPath $backendOut, $backendError -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $publicUrlFile -Force -ErrorAction SilentlyContinue

$listener = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($listener) {
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    $owned = $false
    $managedRootPid = [int]$listener.OwningProcess
    if (Test-Path -LiteralPath $instanceFile) {
        try {
            $savedInstance = Get-Content -Raw -LiteralPath $instanceFile | ConvertFrom-Json
            $savedPid = [int]$savedInstance.pid
            $owned = $savedInstance.workspace -eq $root -and (Test-ProcessDescendant -ProcessId ([int]$listener.OwningProcess) -AncestorId $savedPid)
            if ($owned) { $managedRootPid = $savedPid }
        } catch { $owned = $false }
    }
    if (-not $owned -and $owner.CommandLine) {
        $owned = $owner.CommandLine.IndexOf($backend, [System.StringComparison]::OrdinalIgnoreCase) -ge 0
    }
    if (-not $owned) {
        throw "Port 8000 is occupied by PID $($listener.OwningProcess) ($($owner.Name)). Stop that program or choose another port; PipeDefect-VL will not terminate an unrelated process."
    }
    Write-Host "Stopping stale PipeDefect-VL backend PID $($listener.OwningProcess)..." -ForegroundColor Yellow
    Stop-ManagedProcessTree -ProcessId $managedRootPid
    for ($attempt = 0; $attempt -lt 20 -and (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue); $attempt++) {
        Start-Sleep -Milliseconds 250
    }
}

$frontendListener = Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($frontendListener) {
    $owner = Get-CimInstance Win32_Process -Filter "ProcessId=$($frontendListener.OwningProcess)"
    $frontendOwned = $false
    $frontendRootPid = [int]$frontendListener.OwningProcess
    if (Test-Path -LiteralPath $frontendInstanceFile) {
        try {
            $savedFrontend = Get-Content -Raw -LiteralPath $frontendInstanceFile | ConvertFrom-Json
            $savedFrontendPid = [int]$savedFrontend.pid
            $frontendOwned = $savedFrontend.workspace -eq $root -and (Test-ProcessDescendant -ProcessId ([int]$frontendListener.OwningProcess) -AncestorId $savedFrontendPid)
            if ($frontendOwned) { $frontendRootPid = $savedFrontendPid }
        } catch { $frontendOwned = $false }
    }
    if (-not $frontendOwned -and $owner.CommandLine) {
        $frontendOwned = $owner.CommandLine.IndexOf($frontend, [System.StringComparison]::OrdinalIgnoreCase) -ge 0
    }
    if (-not $frontendOwned) {
        throw "Port 5173 is occupied by PID $($frontendListener.OwningProcess) ($($owner.Name)). PipeDefect-VL will not terminate an unrelated process."
    }
    Write-Host "Stopping stale PipeDefect-VL frontend PID $($frontendListener.OwningProcess)..." -ForegroundColor Yellow
    Stop-ManagedProcessTree -ProcessId $frontendRootPid
    for ($attempt = 0; $attempt -lt 20 -and (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue); $attempt++) {
        Start-Sleep -Milliseconds 250
    }
}

if (Test-Path -LiteralPath $zrokInstanceFile) {
    try {
        $savedZrok = Get-Content -Raw -LiteralPath $zrokInstanceFile | ConvertFrom-Json
        if ($savedZrok.workspace -eq $root) {
            $staleZrok = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$savedZrok.pid)" -ErrorAction SilentlyContinue
            if ($staleZrok -and $zrok -and $staleZrok.ExecutablePath -eq $zrok) {
                Write-Host "Stopping stale PipeDefect-VL zrok2 PID $($staleZrok.ProcessId)..." -ForegroundColor Yellow
                Stop-ManagedProcessTree -ProcessId $staleZrok.ProcessId
            }
            if ($savedZrok.share_token -and $zrok) {
                Invoke-Zrok2 -Arguments @('delete', 'share', [string]$savedZrok.share_token) -AllowFailure | Out-Null
            }
        }
    } catch { }
    Remove-Item -LiteralPath $zrokInstanceFile -Force -ErrorAction SilentlyContinue
}

if ($Mock) {
    $env:PIPESCOPE_INFERENCE_MODE = 'mock'
    Write-Host 'Inference mode: MOCK (not for production)' -ForegroundColor Yellow
}

Write-Host 'Starting backend...'
$backendProcess = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $backend -WindowStyle Hidden -RedirectStandardOutput $backendOut -RedirectStandardError $backendError -PassThru
@{ pid = $backendProcess.Id; workspace = $root; started_at = (Get-Date).ToString('o') } | ConvertTo-Json | Set-Content -LiteralPath $instanceFile -Encoding UTF8

try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Milliseconds 500
        if ($backendProcess.HasExited) { break }
        try {
            $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/health' -TimeoutSec 1
            $features = @($health.features)
            $ready = $health.app_version -eq $expectedVersion -and [int]$health.api_contract_version -ge $expectedContract -and $features -contains 'exact_classifier_contract' -and $features -contains 'gpu_ppocr_v6' -and $features -contains 'structured_progress' -and $features -contains 'cancel_and_purge' -and $features -contains 'multimodal_distance_fusion' -and $features -contains 'trajectory_distance_resolution' -and $features -contains 'engineering_log_export' -and $features -contains 'deterministic_event_descriptions' -and $features -contains 'normal_event_disposition' -and $features -contains 'category_statistics' -and $features -contains 'scrollable_job_activity'
            if (-not $ready) {
                throw "Backend contract mismatch: expected v$expectedVersion contract $expectedContract with deterministic descriptions, disposition, statistics, and paged activity features."
            }
            break
        } catch {
            # The server is still starting.
        }
    }

    if (-not $ready) {
        $details = if (Test-Path $backendError) { Get-Content -LiteralPath $backendError -Raw } else { 'No backend error log was produced.' }
        throw "Backend failed to start. See $backendError`n$details"
    }

    $npm = (Get-Command npm.cmd -ErrorAction Stop).Source
    $frontendOut = Join-Path $runtime 'frontend.out.log'
    $frontendError = Join-Path $runtime 'frontend.error.log'
    Remove-Item -LiteralPath $frontendOut, $frontendError -Force -ErrorAction SilentlyContinue
    Write-Host 'Starting frontend...'
    $frontendProcess = Start-Process -FilePath $npm -ArgumentList 'run','dev','--prefix',$frontend -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput $frontendOut -RedirectStandardError $frontendError -PassThru
    @{ pid = $frontendProcess.Id; workspace = $root; started_at = (Get-Date).ToString('o') } | ConvertTo-Json | Set-Content -LiteralPath $frontendInstanceFile -Encoding UTF8

    $frontendReady = $false
    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        Start-Sleep -Milliseconds 500
        if ($frontendProcess.HasExited) { break }
        try {
            $response = Invoke-WebRequest -Uri 'http://127.0.0.1:5173/' -TimeoutSec 1 -UseBasicParsing
            $frontendReady = $response.StatusCode -eq 200
            if ($frontendReady) { break }
        } catch { }
    }
    if (-not $frontendReady) {
        $details = if (Test-Path $frontendError) { Get-Content -LiteralPath $frontendError -Raw } else { 'No frontend error log was produced.' }
        throw "Frontend failed to start. See $frontendError`n$details"
    }

    $publicUrl = $null
    if (-not $NoZrok) {
        if (-not $zrok -or -not (Test-Path -LiteralPath $zrok)) {
            throw 'zrok2.exe was not found. Add it to PATH, set PIPESCOPE_ZROK2_PATH, place it in %USERPROFILE%\bin, or start with -NoZrok.'
        }
        $zrokStatus = Invoke-Zrok2 -Arguments @('status') -AllowFailure
        if ($zrokStatus.ExitCode -ne 0) {
            throw 'The zrok2 environment is not enabled. Run zrok2 enable <token> once, verify zrok2 status, then retry.'
        }
        $existingZrokShareResponse = (Invoke-Zrok2 -Arguments @('list', 'shares', '--json')).Output | ConvertFrom-Json
        $existingZrokShares = @($existingZrokShareResponse.shares | ForEach-Object { $_.shareToken })
        $zrokOut = Join-Path $runtime 'zrok2.out.log'
        $zrokError = Join-Path $runtime 'zrok2.error.log'
        Remove-Item -LiteralPath $zrokOut, $zrokError -Force -ErrorAction SilentlyContinue
        Write-Host 'Starting temporary zrok2 public share...'
        $zrokProcess = Start-Process -FilePath $zrok -ArgumentList 'share','public','http://127.0.0.1:5173','--headless','--open' -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput $zrokOut -RedirectStandardError $zrokError -PassThru
        $zrokShareToken = $null

        for ($attempt = 0; $attempt -lt 60; $attempt++) {
            Start-Sleep -Milliseconds 500
            if ($zrokProcess.HasExited) { break }
            try {
                $shareResponse = (Invoke-Zrok2 -Arguments @('list', 'shares', '--json')).Output | ConvertFrom-Json
                $shares = @($shareResponse.shares)
                $newShare = $shares |
                    Where-Object { $_.target -eq 'http://127.0.0.1:5173' -and $existingZrokShares -notcontains $_.shareToken } |
                    Sort-Object createdAt -Descending |
                    Select-Object -First 1
                if ($newShare) {
                    $zrokShareToken = $newShare.shareToken
                    $endpoint = @($newShare.frontendEndpoints)[0]
                    if ($endpoint) { $publicUrl = "https://$endpoint" }
                }
                if ($publicUrl) {
                    $publicResponse = Invoke-WebRequest -Uri $publicUrl -TimeoutSec 10 -UseBasicParsing
                    if ($publicResponse.StatusCode -eq 200) { break }
                    $publicUrl = $null
                }
            } catch { $publicUrl = $null }
        }
        if (-not $publicUrl) {
            $details = if (Test-Path $zrokError) { Get-Content -LiteralPath $zrokError -Raw } else { 'No zrok2 error log was produced.' }
            throw "zrok2 failed to create a working HTTPS public share. See $zrokError`n$details"
        }
        @{ pid = $zrokProcess.Id; workspace = $root; executable = $zrok; share_token = $zrokShareToken; public_url = $publicUrl; started_at = (Get-Date).ToString('o') } | ConvertTo-Json | Set-Content -LiteralPath $zrokInstanceFile -Encoding UTF8
        Set-Content -LiteralPath $publicUrlFile -Value $publicUrl -Encoding UTF8
    }

    Write-Host ''
    Write-Host 'PipeDefect-VL v1.0.8 is ready:' -ForegroundColor Green
    Write-Host '  Local Web APP: http://localhost:5173'
    Write-Host '  API docs:     http://localhost:8000/docs'
    if ($publicUrl) {
        Write-Host "  Public URL:   $publicUrl" -ForegroundColor Cyan
        Write-Host '  WARNING: This temporary URL exposes the APP without user authentication. Share it only with authorized testers.' -ForegroundColor Yellow
        Write-Host "  URL file:     $publicUrlFile"
    } else {
        Write-Host '  Public URL:   disabled (-NoZrok)'
    }
    Write-Host 'Press Ctrl+C to stop the backend, frontend, and this zrok2 public share.'
    Write-Host ''
    Wait-Process -Id $frontendProcess.Id
} finally {
    if ($zrokProcess -and -not $zrokProcess.HasExited) {
        Stop-ManagedProcessTree -ProcessId $zrokProcess.Id
    }
    if ($zrokShareToken -and $zrok) {
        Invoke-Zrok2 -Arguments @('delete', 'share', [string]$zrokShareToken) -AllowFailure | Out-Null
    }
    if ($frontendProcess -and -not $frontendProcess.HasExited) {
        Stop-ManagedProcessTree -ProcessId $frontendProcess.Id
    }
    if ($backendProcess -and -not $backendProcess.HasExited) {
        Stop-Process -Id $backendProcess.Id -Force
    }
    Remove-Item -LiteralPath $publicUrlFile -Force -ErrorAction SilentlyContinue
    foreach ($managedInstance in @(
        @{ Path = $frontendInstanceFile; Process = $frontendProcess },
        @{ Path = $zrokInstanceFile; Process = $zrokProcess }
    )) {
        if ($managedInstance.Process -and (Test-Path -LiteralPath $managedInstance.Path)) {
            try {
                $savedInstance = Get-Content -Raw -LiteralPath $managedInstance.Path | ConvertFrom-Json
                if ([int]$savedInstance.pid -eq [int]$managedInstance.Process.Id) { Remove-Item -LiteralPath $managedInstance.Path -Force }
            } catch { }
        }
    }
    if (Test-Path -LiteralPath $instanceFile) {
        try {
            $savedInstance = Get-Content -Raw -LiteralPath $instanceFile | ConvertFrom-Json
            if ([int]$savedInstance.pid -eq [int]$backendProcess.Id) { Remove-Item -LiteralPath $instanceFile -Force }
        } catch { }
    }
}

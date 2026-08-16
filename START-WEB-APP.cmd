@echo off
setlocal

cd /d "%~dp0"

where powershell.exe >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Windows PowerShell was not found.
    echo Install or enable Windows PowerShell, then try again.
    pause
    exit /b 1
)

echo Starting PipeDefect-VL v1.0.8 Web APP...
echo Workspace: %CD%
echo.

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-dev.ps1" %*
set "APP_EXIT_CODE=%ERRORLEVEL%"

if not "%APP_EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] PipeDefect-VL did not start successfully. Exit code: %APP_EXIT_CODE%
    echo Review the error above and .runtime\backend.error.log.
    pause
)

exit /b %APP_EXIT_CODE%

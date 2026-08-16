@echo off
setlocal

cd /d "%~dp0"

where powershell.exe >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Windows PowerShell was not found.
    pause
    exit /b 1
)

echo Starting the PipeDefect-VL native model service...
echo Skip this command when port 8001 is already provided by WSL.
echo.

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-native-model-server.ps1" %*
set "MODEL_EXIT_CODE=%ERRORLEVEL%"

if not "%MODEL_EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] The model service stopped with exit code: %MODEL_EXIT_CODE%
    pause
)

exit /b %MODEL_EXIT_CODE%

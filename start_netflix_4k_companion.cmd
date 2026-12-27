@echo off
setlocal
set "PYTHONDONTWRITEBYTECODE=1"
chcp 65001 >nul
title Netflix & Streaming Win10 4K HDR Companion v4.0 (Dynamic PE64 + Tray + Auto-SDR Lease)
echo ============================================================================
echo  Netflix PlayReady SL3000 & Streaming 4K HDR Companion v4.0 (Windows 10)
echo  Non-LPAC Web Renderer 2-Hook DComp + System Tray + HDR Lease Auto-Restore
echo ============================================================================
set "PY_EXE=%~dp0runtime\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"
"%PY_EXE%" -B "%~dp0netflix_win10_dcomp_companion.py" --self-test
if errorlevel 1 (
    echo [ERROR] Self-test failed. Aborting daemon startup.
    pause
    exit /b 1
)
echo.
"%PY_EXE%" -B "%~dp0netflix_4k_ctl.py" --restart-companion

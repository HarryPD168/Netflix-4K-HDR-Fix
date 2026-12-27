@echo off
setlocal
set "PYTHONDONTWRITEBYTECODE=1"
chcp 65001 >nul
set "PY_EXE=%~dp0runtime\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"
"%PY_EXE%" -B "%~dp0netflix_4k_ctl.py" %*
set "EXIT_CODE=%ERRORLEVEL%"
if "%~1"=="" (
    if not "%EXIT_CODE%"=="0" pause
)
exit /b %EXIT_CODE%

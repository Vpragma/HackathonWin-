@echo off
rem Put the site on the server: check, build, upload, check from outside. ASCII only on purpose.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=py"
"%PY%" "%~dp0scripts\deploy.py" %*
if errorlevel 1 (
    echo.
    pause
)
endlocal

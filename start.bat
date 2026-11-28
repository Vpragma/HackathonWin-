@echo off
rem Start the whole project with one double click: bank, assistant, registry and web UI.
rem Opens the browser at http://localhost:5173. Close this window or press Ctrl+C to stop.
rem This file is ASCII only on purpose: it must work from any folder, including Cyrillic paths.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto run
where py >nul 2>nul
if not errorlevel 1 (
    set "PY=py"
    goto run
)
set "PY=python"
:run
"%PY%" "%~dp0scripts\dev.py" %*
if errorlevel 1 (
    echo.
    pause
)
endlocal

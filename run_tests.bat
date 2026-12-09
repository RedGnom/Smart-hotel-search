@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Run start.bat first to set up .venv.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pytest -v
pause

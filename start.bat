@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==================================================
echo   smart_hotel_search - One-click launcher
echo ==================================================

where python >nul 2>nul
if errorlevel 1 (
    echo [Error] Python not found. Install Python 3.12+ from python.org
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Creating .venv...
    python -m venv .venv
    if errorlevel 1 (
        echo [Error] Failed to create .venv
        pause
        exit /b 1
    )
) else (
    echo [1/3] Virtual environment .venv found.
)

".venv\Scripts\python.exe" -c "import fastapi, uvicorn, bs4, socksio" >nul 2>nul
if errorlevel 1 (
    echo [2/3] Installing requirements...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [2/3] Proxy/SOCKS issue detected, retrying direct connection...
        setlocal
        set HTTP_PROXY=
        set HTTPS_PROXY=
        set ALL_PROXY=
        set http_proxy=
        set https_proxy=
        set all_proxy=
        set NO_PROXY=*
        ".venv\Scripts\python.exe" -m pip install -r requirements.txt
        if errorlevel 1 (
            endlocal
            echo [Error] Failed to install requirements
            pause
            exit /b 1
        )
        endlocal
    )
) else (
    echo [2/3] Dependencies are ready.
)

if not exist ".env" (
    echo [2/3] Creating .env from .env.example...
    copy /Y ".env.example" ".env" >nul
)

echo [3/3] Starting server and opening browser...
".venv\Scripts\python.exe" -m app.launcher
pause

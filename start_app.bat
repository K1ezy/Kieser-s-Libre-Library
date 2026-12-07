@echo off
setlocal EnableExtensions
title Libre Library Launcher

:: Always run from this script's own folder so relative paths resolve reliably.
cd /d "%~dp0"

:: Runtime performance & offline-first env vars
set "PYTHONUTF8=1"
set "ANONYMIZED_TELEMETRY=False"
set "TOKENIZERS_PARALLELISM=false"
set "USE_NGROK=1"
if /I "%~1"=="--local" set "USE_NGROK=0"
if /I "%~1"=="--no-ngrok" set "USE_NGROK=0"

echo ===================================================
echo             Starting Libre-Library
echo ===================================================

:: 1. Verify Python Virtual Environment
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERROR] Virtual environment not found in "%CD%\.venv"!
    echo         Create it with:  python -m venv .venv
    echo         Then install:    .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

:: 2. Fast stale-process cleanup (skip slow netstat scan if port 8080 is already free)
tasklist /FI "IMAGENAME eq ngrok.exe" 2>nul | find /I "ngrok.exe" >nul
if %errorlevel%==0 (
    echo [*] Stopping existing Ngrok tunnel...
    taskkill /F /IM ngrok.exe >nul 2>&1
)

curl.exe -s --max-time 0.3 http://127.0.0.1:8080/healthz >nul 2>&1
if %errorlevel%==0 (
    echo [*] Clearing stale process on port 8080...
    for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8080 " ^| findstr "LISTENING"') do (
        taskkill /F /PID %%a >nul 2>&1
    )
)

:: 3. Start the local Gemma server when selected in the local configuration.
"%PY%" -c "from core.config import settings; raise SystemExit(not (settings.AI_PROVIDER.lower() == 'openai' and settings.OPENAI_API_BASE.rstrip('/') == 'http://127.0.0.1:8091/v1' and settings.OPENAI_MODEL == 'libre-gemma4-e4b'))"
if not errorlevel 1 (
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "scripts\start_gemma4.ps1"
    if errorlevel 1 echo [WARNING] Gemma could not start. TARS chat may be unavailable.
)

:: 4. Launch Libre-Library Server and Ngrok Tunnel in parallel
echo [1/2] Launching Libre-Library Web App on port 8080...
start "Libre Library Server" cmd /k "%PY% main.py"

if not "%USE_NGROK%"=="1" goto skip_ngrok
if not exist "ngrok.exe" goto missing_ngrok
echo [2/2] Launching Ngrok Tunnel in parallel...
start "Ngrok Tunnel" cmd /k "ngrok.exe http 8080"
goto wait_server_init

:missing_ngrok
echo [INFO] ngrok.exe not found - running in local-only mode.
set "USE_NGROK=0"
goto wait_server_init

:skip_ngrok
echo [2/2] Local-only mode. Skipping Ngrok.

:wait_server_init
:: 5. Fast readiness poll via native curl.exe against /healthz (every ~300ms, up to ~20s)
echo [*] Waiting for http://127.0.0.1:8080/healthz ...
set /a TRIES=0
:wait_server
curl.exe -sf --max-time 1 http://127.0.0.1:8080/healthz >nul 2>&1
if %errorlevel%==0 goto server_ready
set /a TRIES+=1
if %TRIES% geq 60 (
    echo [WARNING] Server is still warming up on port 8080 - check the server window.
    goto server_ready
)
ping -n 1 -w 300 192.0.2.1 >nul 2>&1
goto wait_server

:server_ready
set "NGROK_URL="
if not "%USE_NGROK%"=="1" goto show_status

set /a NTRIES=0
:wait_ngrok
for /f "usebackq delims=" %%u in (`"%PY%" -c "import urllib.request,json; d=json.loads(urllib.request.urlopen('http://127.0.0.1:4040/api/tunnels',timeout=1).read()); print(d['tunnels'][0]['public_url'] if d.get('tunnels') else '')" 2^>nul`) do set "NGROK_URL=%%u"
if defined NGROK_URL goto show_status
set /a NTRIES+=1
if %NTRIES% geq 12 goto show_status
ping -n 1 -w 300 192.0.2.1 >nul 2>&1
goto wait_ngrok

:show_status
echo.
echo ===================================================
echo [ONLINE] Local access:  http://localhost:8080
if "%USE_NGROK%"=="1" (
    if defined NGROK_URL (
        echo [ONLINE] Public access: %NGROK_URL%
    ) else (
        echo [ONLINE] Public access: Check the Ngrok window URL!
    )
)
echo ===================================================
timeout /t 2 /nobreak >nul
endlocal

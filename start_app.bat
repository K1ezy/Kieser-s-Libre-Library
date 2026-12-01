@echo off
title Libre Library Launcher

:: Always run from this script's own folder, so relative paths (.venv, main.py,
:: ngrok.exe) resolve correctly no matter how the launcher is invoked.
cd /d "%~dp0"

echo ===================================================
echo             Starting Libre-Library
echo ===================================================

:: 1. Check Python Virtual Environment
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found in "%CD%\.venv"!
    echo         Create it with:  python -m venv .venv
    echo         then install deps: .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b
)

:: 2. Terminate stale processes holding port 8080 or ngrok tunnel
echo [*] Cleaning stale port 8080 and existing ngrok tunnel...
taskkill /F /IM ngrok.exe >nul 2>&1
for /f "tokens=5" %%a in ('netstat -aon ^| findstr :8080 ^| findstr LISTENING') do taskkill /F /PID %%a >nul 2>&1

:: 3. Launch Libre-Library in a new window
echo [1/2] Launching Libre-Library Web App on port 8080...
start "Libre Library Server" cmd /k ".venv\Scripts\python.exe main.py"

:: 3. Wait until Libre-Library is listening on port 8080 (up to 20s)
echo [*] Waiting for server on port 8080...
set /a WAIT_TRIES=0
:wait_server
netstat -ano | findstr ":8080 " | findstr "LISTENING" >nul 2>&1
if %errorlevel%==0 goto server_ready
set /a WAIT_TRIES+=1
if %WAIT_TRIES% geq 20 (
    echo [WARNING] Server took longer than 20s to bind port 8080. Starting Ngrok anyway...
    goto server_ready
)
timeout /t 1 /nobreak >nul
goto wait_server

:server_ready
:: 4. Launch Ngrok Tunnel (preserve real Host header so NiceGUI/CORS stay same-origin)
echo [2/2] Launching Ngrok Tunnel for public web access...
if exist "ngrok.exe" (
    start "Ngrok Tunnel" cmd /k "ngrok.exe http 8080"
) else (
    echo [WARNING] ngrok.exe not found in root directory!
)

:: 5. Fetch and display the live public Ngrok URL once ready
timeout /t 3 /nobreak >nul
for /f "usebackq delims=" %%u in (`powershell -NoProfile -Command "try { (Invoke-RestMethod 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 3).tunnels[0].public_url } catch { '' }"`) do set "NGROK_URL=%%u"

echo.
echo ===================================================
echo [ONLINE] Local access:  http://localhost:8080
if defined NGROK_URL (
    echo [ONLINE] Public access: %NGROK_URL%
) else (
    echo [ONLINE] Public access: Check the Ngrok window URL!
)
echo ===================================================
timeout /t 5

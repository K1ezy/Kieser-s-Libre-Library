# Libre-Library — Agent Operations Guide

This file tells AI coding agents (Codex, Claude Code, Antigravity / Gemini, Cursor, Copilot) how to start, inspect, restart, and stop the local hardware **Libre-Library** stack cleanly on this Windows PC (`D:\Libre-Library`).

## Local Hardware Stack (`start_app.bat`)

When the user asks (by voice or text) to **turn on**, **start**, **boot**, **restart**, **check**, **pause**, or **stop** `start_app.bat` / local Libre-Library / ngrok:

* **Start or cleanly restart (MongoDB + GPU Gemma 4 + Libre-Library + Ngrok + Watchdog/Keep-Awake):**
  ```powershell
  .\start_app.bat
  ```
* **Check status of all 5 services and print live URLs:**
  ```powershell
  .\start_app.bat status
  ```
* **Stop / pause everything cleanly (stops watchdog, restores normal Windows sleep, closes Ngrok public URL, stops web app & frees GPU VRAM; keeps MongoDB service running):**
  ```powershell
  .\start_app.bat stop
  ```
  *(Equivalent to double-clicking `stop_app.bat`.)*
* **Start in local-only mode (no Ngrok tunnel):**
  ```powershell
  .\start_app.bat --local
  ```

## How It Works
* `start_app.bat` is **100% non-interactive** (no `pause`, no `timeout`) and delegates to `scripts\localhost_ctl.ps1`.
* All long-running processes (`main.py`, `ngrok.exe`, `scripts\localhost_watchdog.ps1`) are launched via `Win32_Process.Create` so they **stay alive after the agent's shell exits**.
* While active, `scripts\localhost_watchdog.ps1` keeps Windows awake (`SetThreadExecutionState`) and automatically recovers `main.py` or `ngrok.exe` if either drops.
* Runtime logs and PIDs live in `logs/` (`logs\server.log`, `logs\ngrok.log`, `logs\watchdog.log`, `logs\runtime_pids.json`).

## Security Rules
* **Never** print, echo, or commit `.env`, `SECRET_KEY`, `MONGO_ROOT_PASSWORD`, `OPENAI_API_KEY`, `ngrok.yml` authtokens, or private `.pem` SSH keys.
* Read `NGROK_DOMAIN` only via `start_app.bat` / `scripts\localhost_ctl.ps1` from gitignored `.env`.

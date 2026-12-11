# Libre-Library (Claude Code Instructions)

See [AGENTS.md](AGENTS.md) for full repository operations.

## Quick Localhost + Ngrok Commands (Windows)
When the user asks to turn on, start, check, pause, or stop `start_app.bat` / local Libre-Library:
- Start / restart: `.\start_app.bat`
- Check status: `.\start_app.bat status`
- Stop / pause: `.\start_app.bat stop` (or `.\stop_app.bat`)
- Local only (no Ngrok): `.\start_app.bat --local`

`start_app.bat` is non-interactive, detaches processes cleanly via `Win32_Process.Create` so they survive after shell exit, writes logs to `logs/`, and never prints secrets.

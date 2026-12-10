@echo off
rem Starts the app, each part in its own window, then opens the web UI in your browser:
rem   backend (API, :8100) - web UI (:8602)
rem Double-click this file (or run `start.bat`). Close the windows to stop the app.
cd /d "%~dp0"

start "agent-backend (close to stop)" cmd /k uv run agent-backend
start "web-ui (close to stop)" cmd /k uv run python web/serve.py

echo Starting... the app opens in your browser in a few seconds.
timeout /t 6 /nobreak >nul
start "" http://127.0.0.1:8602

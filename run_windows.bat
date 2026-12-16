@echo off
REM CUTCRAFT on Windows: creates a virtual env on first run, then starts the studio.
cd /d %~dp0
where ffmpeg >nul 2>nul || (echo FFmpeg not found. Install it with:  winget install Gyan.FFmpeg   then reopen this window. & pause & exit /b 1)
if not exist .venv ( python -m venv .venv && call .venv\Scripts\activate && pip install -e ".[asr,scenes]" ) else ( call .venv\Scripts\activate )
python -m cutcraft doctor
python -m cutcraft serve

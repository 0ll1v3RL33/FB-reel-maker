@echo off
cd /d "%~dp0"
where ffmpeg >nul 2>nul || (echo FFmpeg not found. Install it with:  winget install Gyan.FFmpeg   then reopen this window. & pause & exit /b)
if not exist .venv (
  echo First run: setting up...
  python -m venv .venv || (echo Python not found. Install Python 3 from python.org and tick "Add to PATH". & pause & exit /b)
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python -m pip install -U yt-dlp -q
.venv\Scripts\python app.py
pause

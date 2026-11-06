@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo Project Python is missing. See docs\USER_HISTORY_RESEARCH.md for installation.
  pause
  exit /b 2
)
".venv\Scripts\python.exe" "scripts\history-research-gui.py"
if errorlevel 1 pause

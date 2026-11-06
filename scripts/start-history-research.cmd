@echo off
setlocal
cd /d "%~dp0.."
if errorlevel 1 exit /b 2
if not exist ".venv\Scripts\python.exe" (
  echo Project Python is missing. See docs\USER_HISTORY_RESEARCH.md for installation.
  pause
  exit /b 2
)
".venv\Scripts\python.exe" "scripts\history-research-gui.py"
set "RESEARCH_EXIT=%ERRORLEVEL%"
if not "%RESEARCH_EXIT%"=="0" pause
exit /b %RESEARCH_EXIT%

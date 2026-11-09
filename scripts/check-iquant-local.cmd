@echo off
setlocal
cd /d "%~dp0.."
if errorlevel 1 exit /b 2
if not exist ".venv\Scripts\python.exe" (
  echo Project Python is missing. Read docs\USER_IQUANT_READONLY.md.
  pause
  exit /b 2
)
".venv\Scripts\python.exe" -I -B "scripts\iquant_readonly_check.py" --gui
set "IQUANT_CHECK_EXIT=%ERRORLEVEL%"
if "%IQUANT_CHECK_EXIT%"=="2" pause
exit /b %IQUANT_CHECK_EXIT%

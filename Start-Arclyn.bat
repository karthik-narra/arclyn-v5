@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing local Python environment. See README.md
  pause
  exit /b 1
)
if /i "%ARCLYN_MODE%"=="demo" (
  echo Read-only demo mode uses the Uvicorn command in docs\OPERATIONS.md.
  exit /b 1
)
set "browser="
if /i "%~1"=="--no-browser" set "browser=--no-browser"
".venv\Scripts\python.exe" -B -u scripts\arclyn_session.py %browser%
if errorlevel 1 pause

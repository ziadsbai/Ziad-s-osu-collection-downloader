@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python 3 is required to run from source.
  pause
  exit /b 1
)
py -3 app.py

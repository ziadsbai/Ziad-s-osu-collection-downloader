@echo off
setlocal
cd /d "%~dp0"
title Build Ziad's osu collection downloader

echo.
echo  Ziad's osu collection downloader - Windows build
echo ===============================

where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher was not found.
  echo Install Python 3.10 or newer from https://www.python.org/downloads/windows/
  echo During setup, enable the option to add Python to PATH.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating build environment...
  py -3 -m venv .venv
  if errorlevel 1 goto :error
)

echo Installing app and EXE dependencies...
.venv\Scripts\python.exe -m pip install --upgrade pip pyinstaller -r requirements.txt
if errorlevel 1 goto :error

echo Building the Windows executable...
.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm --onefile --windowed --name ziads-osu-collection-downloader --icon assets\osu-collect.ico --collect-all webview --collect-all PIL --hidden-import collector_browser --distpath dist --workpath build\pyinstaller app.py
if errorlevel 1 goto :error

echo.
echo Build complete:
echo %CD%\dist\ziads-osu-collection-downloader.exe
echo.
start "" "%CD%\dist"
pause
exit /b 0

:error
echo.
echo Build failed. Read the error above, then try again.
pause
exit /b 1

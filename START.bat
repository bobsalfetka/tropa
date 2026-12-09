@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run SETUP.bat first.
  if /i not "%~1"=="--no-pause" pause
  exit /b 1
)
if not defined TROPNIK_PORT set "TROPNIK_PORT=5000"
echo Open http://127.0.0.1:%TROPNIK_PORT% in your browser.
".venv\Scripts\python.exe" app.py
if errorlevel 1 if /i not "%~1"=="--no-pause" pause

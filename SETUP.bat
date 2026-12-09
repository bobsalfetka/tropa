@echo off
cd /d "%~dp0"
set "TROPNIK_PY=python"
if exist "%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" set "TROPNIK_PY=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
"%TROPNIK_PY%" -m venv .venv || goto failed
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m pip install --no-index --find-links wheels -r requirements.txt
  if errorlevel 1 ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
  ".venv\Scripts\python.exe" -m flask --app app init-db || goto failed
) else (
  goto failed
)
echo Setup complete. Open START.bat.
if /i not "%~1"=="--no-pause" pause
exit /b 0
:failed
echo Setup failed. Verify Python 3.11+ and access to PyPI. See README.md.
if /i not "%~1"=="--no-pause" pause
exit /b 1

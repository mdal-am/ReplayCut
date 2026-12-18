@echo off
setlocal
cd /d "%~dp0"
set "RC_PY=python"
py -3.11 -V >nul 2>nul
if not errorlevel 1 set "RC_PY=py -3.11"
if not exist ".venv\Scripts\python.exe" (
  echo Setting up ReplayCut. This first run needs internet access.
  %RC_PY% -m venv .venv || goto :failed
)
fc /b requirements.txt .venv\installed.txt >nul 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip --disable-pip-version-check install -r requirements.txt || goto :failed
  copy /y requirements.txt .venv\installed.txt >nul
)
echo Opening ReplayCut at http://127.0.0.1:8765/
echo Keep this window open while processing. Press Ctrl+C to stop ReplayCut.
if defined REPLAYCUT_HEADLESS (
  ".venv\Scripts\python.exe" -B run.py
) else (
  ".venv\Scripts\python.exe" -B run.py --open
)
if errorlevel 1 goto :failed
exit /b 0
:failed
echo ReplayCut could not start. Check the message above. Python 3.11 or newer and internet are needed on first run.
pause
exit /b 1

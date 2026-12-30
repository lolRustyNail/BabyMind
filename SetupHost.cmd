@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where py >nul 2>&1
  if errorlevel 1 (
    python -m venv .venv
  ) else (
    py -3.12 -m venv .venv
  )
  if errorlevel 1 goto failed
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -c "import sys;sys.exit(sys.version_info[:2] != (3,12))" || goto failed
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt || goto failed
"%PY%" -X utf8 -m host_app --version || goto failed
echo Ready. Run HostDemo.cmd or Host.cmd.
exit /b 0
:failed
echo Setup failed. Check Python 3.12, pip and network access.
if /i not "%~1"=="--batch" pause
exit /b 1

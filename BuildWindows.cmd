@echo off
setlocal
cd /d "%~dp0"
call SetupHost.cmd --batch
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -X utf8 build_host_release.py --native
if errorlevel 1 goto fail
echo Native packages are in outputs\release
exit /b 0
:fail
if /i not "%~1"=="--batch" pause
exit /b 1

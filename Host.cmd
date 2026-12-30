@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -X utf8 -m host_app --window
if errorlevel 1 pause

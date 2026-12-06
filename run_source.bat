@echo off
cd /d "%~dp0"
set "PY=..\.venv\Scripts\pythonw.exe"
if not exist "%PY%" set "PY=pythonw.exe"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%PY%' -ArgumentList 'garden_app.py' -WorkingDirectory '%CD%' -Verb RunAs"

@echo off
cd /d "%~dp0"
if exist "..\.venv\Scripts\python.exe" (
    "..\.venv\Scripts\python.exe" garden_app.py
) else (
    python garden_app.py
)
pause

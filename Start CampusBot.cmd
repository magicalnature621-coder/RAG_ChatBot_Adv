@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Follow README.md to set up the Python environment first.
 pause
 exit /b 1
)
echo CampusBot is starting. Open http://127.0.0.1:8000/
.venv\Scripts\python.exe run.py
pause

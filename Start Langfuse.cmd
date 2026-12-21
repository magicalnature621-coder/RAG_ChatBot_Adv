@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo First install CampusBot using README.md.
 pause
 exit /b 1
)
docker info >nul 2>nul
if errorlevel 1 docker desktop start --timeout 150
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m scripts.langfuse_local start
if errorlevel 1 goto fail
echo Sign in with the account in .runtime\Langfuse-login.txt
start "" "http://127.0.0.1:3000/project/campusbot/traces"
exit /b 0
:fail
echo Could not start monitoring. Check Docker Desktop and compose logs.
pause
exit /b 1

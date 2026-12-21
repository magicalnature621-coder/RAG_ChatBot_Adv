@echo off
setlocal
cd /d "%~dp0"
if not exist ".runtime" mkdir ".runtime"
if not exist ".runtime\groq.env" (
  >".runtime\groq.env" echo GROQ_API_KEY=
)
start "" notepad.exe "%CD%\.runtime\groq.env"

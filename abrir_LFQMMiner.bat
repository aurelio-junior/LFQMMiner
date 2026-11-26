@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Rode primeiro scripts\instalar.bat
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" LFQMMiner.pyw

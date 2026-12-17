@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -NoBrowser
if errorlevel 1 goto failed
set "KAKI_DATA_DIR="
"%~dp0.venv311\Scripts\python.exe" -B "%~dp0backend\open_product.py"
if errorlevel 1 goto failed
exit /b 0
:failed
pause
exit /b 1

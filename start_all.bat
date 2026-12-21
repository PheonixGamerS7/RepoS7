@echo off
REM Opens the server and the camera in two windows, then opens the dashboard.
cd /d "%~dp0"
if not exist venv\Scripts\python.exe (
    echo The virtual environment is missing. Run setup.bat first.
    pause
    exit /b 1
)
start "HSM Server" /D "%~dp0" cmd /k venv\Scripts\python.exe manage.py serve
timeout /t 3 /nobreak >nul
start "HSM Camera" /D "%~dp0" cmd /k venv\Scripts\python.exe manage.py detect
start "" "http://127.0.0.1:5000/dashboard"
exit /b 0

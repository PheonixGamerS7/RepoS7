@echo off
REM Creates the virtual environment, installs the packages and runs the health check.
setlocal
cd /d "%~dp0"
echo === Smart Home Security Module: setup ===

set PY=python
where py >nul 2>nul && py -3.12 -c "import sys" >nul 2>nul && set PY=py -3.12

if not exist venv\Scripts\python.exe (
    echo Creating virtual environment in venv ...
    %PY% -m venv venv
    if errorlevel 1 goto :fail
)

call venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo.
echo Downloading the face models (about 37 MB, only the first time) ...
python manage.py get-models

echo.
python manage.py doctor --no-camera
echo.
echo Setup finished. Next step:  python manage.py enroll YourName
pause
exit /b 0

:fail
echo.
echo Setup failed. Read the message above.
echo If it says a timeout or "could not find a version", check your internet
echo connection (or proxy/VPN), then run setup.bat again.
pause
exit /b 1

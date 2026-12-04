@echo off
setlocal
title Fake Profile Detector

rem Find manage.py (works from the outer or inner folder)
if not exist "%~dp0manage.py" (
  if exist "%~dp0fake_profile_detector\manage.py" (
    cd /d "%~dp0fake_profile_detector"
  ) else (
    echo Could not find manage.py. Put this file inside the fake_profile_detector folder.
    pause
    exit /b 1
  )
) else (
  cd /d "%~dp0"
)

echo Working in: %cd%
echo.

if not exist venv (
  echo Creating virtual environment...
  python -m venv venv
  if errorlevel 1 (
    echo Python was not found. Install Python from python.org and tick "Add Python to PATH".
    pause
    exit /b 1
  )
)

call venv\Scripts\activate

echo Installing requirements...
python -m pip install -r requirements.txt -q

echo Setting up database...
python manage.py migrate

echo.
echo Opening http://127.0.0.1:8000/ in your browser...
start "" http://127.0.0.1:8000/
echo Press Ctrl+C in this window to stop the server.
echo.
python manage.py runserver

pause

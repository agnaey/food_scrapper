@echo off
cd /d "%~dp0"
"%~dp0..\env\Scripts\python.exe" manage.py migrate --noinput
echo.
echo Plate is starting: open http://127.0.0.1:8001/ in your browser
"%~dp0..\env\Scripts\python.exe" manage.py runserver 127.0.0.1:8001

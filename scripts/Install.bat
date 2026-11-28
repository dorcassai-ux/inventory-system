@echo off
REM One-time setup: create venv, install dependencies, migrate, collectstatic
cd /d "%~dp0\.."
echo Installing Inventory Management System...
if not exist venv (
    python -m venv venv
    echo Virtual environment created.
)
call venv\Scripts\activate.bat
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
echo.
echo Installation complete.
echo Run Start_Server.bat to start the application.
echo Create an admin user with: python manage.py createsuperuser
pause

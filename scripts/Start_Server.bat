@echo off
REM Start the Inventory Management System on the local server (LAN access)
cd /d "%~dp0\.."
call venv\Scripts\activate.bat
echo.
echo Inventory Management System
echo ---------------------------
echo Local:   http://127.0.0.1:8000/
echo From LAN: http://YOUR-SERVER-IP:8000/
echo (Find server IP with: ipconfig)
echo.
echo Press Ctrl+C to stop the server.
echo ---------------------------
python manage.py runserver 0.0.0.0:8000
pause

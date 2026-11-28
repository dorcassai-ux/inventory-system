@echo off
REM Backup database to backups\full_backup.json
cd /d "%~dp0\.."
if not exist backups mkdir backups
call venv\Scripts\activate.bat
set BACKUP_FILE=backups\full_backup.json
python manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.Permission --indent 2 -o %BACKUP_FILE%
echo Backup saved to %BACKUP_FILE%
pause

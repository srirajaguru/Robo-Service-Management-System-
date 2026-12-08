@echo off
setlocal
set "ROOT=%~dp0"
set "PYTHON=%ROOT%env\Scripts\python.exe"
set "SCRIPT=%ROOT%scripts\backup_restore.py"

if not exist "%PYTHON%" (
    echo [ERROR] Python virtual environment not found at "%PYTHON%".
    pause
    exit /b 1
)

echo Creating backup of database, settings, and media files...
"%PYTHON%" "%SCRIPT%" backup
if errorlevel 1 (
    echo.
    echo [ERROR] Backup failed!
    pause
    exit /b 1
)

echo.
echo Tip: Copy the latest .zip file from "%ROOT%backups\" to a USB drive or cloud storage before changing OS.
echo.
pause


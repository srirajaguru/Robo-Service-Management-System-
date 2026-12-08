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

if "%~1"=="" (
    "%PYTHON%" "%SCRIPT%" restore
) else (
    "%PYTHON%" "%SCRIPT%" restore "%~1"
)

if errorlevel 1 (
    echo.
    echo [ERROR] Restore failed. Make sure the server is stopped first ^(run ROBO_Stop.bat^).
)
echo.
pause


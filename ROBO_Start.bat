@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

if not exist "%ROOT%\env\Scripts\python.exe" (
    echo Virtual environment not found. Launching one-time setup...
    call "%ROOT%\ROBO_Setup.bat"
    exit /b %errorlevel%
)

set "PYTHON=%ROOT%\env\Scripts\python.exe"
set "PYTHONW=%ROOT%\env\Scripts\pythonw.exe"
if not exist "%PYTHONW%" set "PYTHONW=%PYTHON%"

:: Launch server completely detached in background if not already running
"%PYTHON%" "%ROOT%\scripts\office_setup.py" --is-running >nul 2>&1
if errorlevel 1 (
    start "" "%PYTHONW%" "%ROOT%\scripts\server_launcher.py" --background
    "%PYTHON%" "%ROOT%\scripts\office_setup.py" --wait-ready
    if errorlevel 1 (
        echo.
        echo [ERROR] Server did not respond in time. Check "%ROOT%\logs\server.log".
        if exist "%ROOT%\logs\server.log" powershell -NoProfile -Command "Get-Content '%ROOT%\logs\server.log' -Tail 15"
        pause
        exit /b 1
    )
)

set "LOCAL_URL="
for /f "usebackq delims=" %%U in (`""%PYTHON%" "%ROOT%\scripts\office_setup.py" --print-local-url"`) do set "LOCAL_URL=%%U"
if "%LOCAL_URL%"=="" set "LOCAL_URL=http://127.0.0.1:8000/"
start "" "%LOCAL_URL%"

"%PYTHON%" "%ROOT%\scripts\server_launcher.py" --show-urls
echo.
echo Website opened in your browser. Server stays running in the background.
powershell -NoProfile -Command "Start-Sleep -Seconds 2" >nul 2>&1

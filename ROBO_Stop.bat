@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "PYTHON=%ROOT%\env\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo [ERROR] Python environment not found at "%PYTHON%".
    pause
    exit /b 1
)

echo Stopping ROBO Service Management Server...
"%PYTHON%" "%ROOT%\scripts\server_launcher.py" --stop
if errorlevel 1 (
    net session >nul 2>&1
    if errorlevel 1 (
        echo Requesting Administrator permission to stop the background service...
        powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $p = Start-Process -FilePath '%PYTHON%' -ArgumentList '\"%ROOT%\scripts\server_launcher.py\" --stop' -Verb RunAs -Wait -PassThru; exit $p.ExitCode } catch { exit 1 }"
        if errorlevel 1 (
            echo [ERROR] Could not stop the server. Right-click ROBO_Stop.bat and choose "Run as administrator".
        ) else (
            echo Server stopped successfully.
        )
    )
)
echo.
pause


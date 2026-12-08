@echo off
setlocal
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

echo =================================================================
echo   ROBO DIGITAL COMPUTERS - Complete Office Server Setup
echo =================================================================
echo.

:: Step 1: Ensure Python virtual environment exists (supports fresh Windows OS)
if not exist "%ROOT%\env\Scripts\python.exe" (
    echo [1/4] Creating Python environment and installing packages...
    set "SYS_PY="
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 set "SYS_PY=python"
    if not defined SYS_PY (
        py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
        if not errorlevel 1 set "SYS_PY=py -3"
    )
    if not defined SYS_PY (
        echo [ERROR] Python 3.10+ is not installed or not in PATH.
        echo Please install Python 3.11+ from python.org ^(check "Add Python to PATH"^) and re-run this file.
        pause
        exit /b 1
    )
    %SYS_PY% -m venv "%ROOT%\env"
    if errorlevel 1 (
        echo [ERROR] Failed to create Python virtual environment.
        pause
        exit /b 1
    )
    "%ROOT%\env\Scripts\python.exe" -m pip install --upgrade pip
    "%ROOT%\env\Scripts\python.exe" -m pip install -r "%ROOT%\config\requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install required Python packages.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Python environment already ready.
)

set "PYTHON=%ROOT%\env\Scripts\python.exe"
set "PYTHONW=%ROOT%\env\Scripts\pythonw.exe"
if not exist "%PYTHONW%" set "PYTHONW=%PYTHON%"

:: Step 2: Configure Office LAN IP, Port, Extra Backup Folder, and Auto-Restore if needed
echo [2/4] Configuring Office LAN IP and Backup settings...
"%PYTHON%" "%ROOT%\scripts\office_setup.py"
if errorlevel 1 (
    echo [ERROR] Office setup failed.
    pause
    exit /b 1
)

:: Step 3: Create Desktop Shortcut on this Server PC
echo [3/4] Creating Desktop shortcut "ROBO Service Management"...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "try { " ^
  "  $WshShell = New-Object -ComObject WScript.Shell; " ^
  "  $Desktop = [Environment]::GetFolderPath('Desktop'); " ^
  "  if (-not $Desktop -or -not (Test-Path $Desktop)) { $Desktop = [Environment]::GetFolderPath('DesktopDirectory') }; " ^
  "  if (-not $Desktop -or -not (Test-Path $Desktop)) { $Desktop = Join-Path $env:USERPROFILE 'Desktop' }; " ^
  "  if (-not (Test-Path $Desktop)) { throw 'Desktop folder not found' }; " ^
  "  $Shortcut = $WshShell.CreateShortcut((Join-Path $Desktop 'ROBO Service Management.lnk')); " ^
  "  $Shortcut.TargetPath = '%ROOT%\ROBO_Start.bat'; " ^
  "  $Shortcut.WorkingDirectory = '%ROOT%'; " ^
  "  $Shortcut.Description = 'Start and Open ROBO Digital Service Management'; " ^
  "  $Shortcut.Save(); " ^
  "  Write-Host ('  Shortcut created at: ' + (Join-Path $Desktop 'ROBO Service Management.lnk')) " ^
  "} catch { Write-Warning ('Could not create Desktop shortcut: ' + $_) }"

:: Step 4: Configure Windows Firewall & Auto-Start (elevated via UAC if needed)
echo [4/4] Configuring Windows Firewall, Boot Auto-Start, and Daily Backup...
net session >nul 2>&1
if errorlevel 1 (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $p = Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%ROOT%\scripts\install_autostart.ps1\" -ProjectRoot \"%ROOT%\" -PauseOnError' -Verb RunAs -Wait -PassThru; exit $p.ExitCode } catch { Write-Host $_; exit 1 }"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\scripts\install_autostart.ps1" -ProjectRoot "%ROOT%"
)
if errorlevel 1 (
    echo [WARNING] Firewall / Boot Auto-Start setup was cancelled or did not complete.
    echo           You can still start the server manually using ROBO_Start.bat.
)

:: Ensure server is running even if UAC was declined, then open browser
"%PYTHON%" "%ROOT%\scripts\office_setup.py" --is-running >nul 2>&1
if errorlevel 1 (
    start "" "%PYTHONW%" "%ROOT%\scripts\server_launcher.py" --background
)
"%PYTHON%" "%ROOT%\scripts\office_setup.py" --wait-ready
if errorlevel 1 (
    echo.
    echo [ERROR] Server did not respond in time. Check "%ROOT%\logs\server.log".
    pause
    exit /b 1
)

set "LOCAL_URL="
for /f "usebackq delims=" %%U in (`""%PYTHON%" "%ROOT%\scripts\office_setup.py" --print-local-url"`) do set "LOCAL_URL=%%U"
if "%LOCAL_URL%"=="" set "LOCAL_URL=http://127.0.0.1:8000/"
echo.
echo Opening website at %LOCAL_URL% ...
start "" "%LOCAL_URL%"

echo.
"%PYTHON%" "%ROOT%\scripts\server_launcher.py" --show-urls
echo.
echo Setup Complete!
echo - Double-click "ROBO Service Management" on your Desktop anytime to open the website.
echo - Copy "Open_ROBO_Client.url" from this folder to other office PCs to open it over LAN.
echo - Run "backup_data.bat" anytime ^(plus daily 9:00 PM auto-backup^) to protect data for OS changes.
echo.
pause


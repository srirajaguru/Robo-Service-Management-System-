param(
    [string]$ProjectRoot,
    [switch]$PauseOnError
)

$ErrorActionPreference = "Stop"

try {
    $PythonW = Join-Path $ProjectRoot "env\Scripts\pythonw.exe"
    $Python = Join-Path $ProjectRoot "env\Scripts\python.exe"
    if (-not (Test-Path $PythonW)) {
        $PythonW = $Python
    }
    $Launcher = Join-Path $ProjectRoot "scripts\server_launcher.py"
    $BackupScript = Join-Path $ProjectRoot "scripts\backup_restore.py"
    $EnvFile = Join-Path $ProjectRoot "config\.env"

    $Port = 8000
    if (Test-Path $EnvFile) {
        foreach ($line in Get-Content $EnvFile) {
            if ($line -match "^\s*SERVER_PORT\s*=\s*(\d+)\s*$") {
                $Port = [int]$Matches[1]
            }
        }
    }

    $ServerTaskName = "ROBO_Service_Management_Server"
    $BackupTaskName = "ROBO_Service_Management_DailyBackup"
    $RuleName = "ROBO Digital Service Management (Port $Port)"

    if (-not (Test-Path $Python)) {
        throw "Virtual environment not found at $Python"
    }

    Write-Host "[1/4] Opening Windows Firewall port $Port for office local network (LAN/Wi-Fi)..."
    Get-NetFirewallRule -DisplayName "ROBO Digital Service Management*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue
    New-NetFirewallRule -DisplayName $RuleName `
        -Direction Inbound `
        -Protocol TCP `
        -LocalPort $Port `
        -RemoteAddress LocalSubnet `
        -Action Allow `
        -Profile Any | Out-Null

    Write-Host "[2/4] Registering Windows Startup Task '$ServerTaskName'..."
    $ServerAction = New-ScheduledTaskAction `
        -Execute $PythonW `
        -Argument "`"$Launcher`" --background" `
        -WorkingDirectory $ProjectRoot
    $ServerTrigger = New-ScheduledTaskTrigger -AtStartup
    $ServerSettings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Days 0) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1)
    $Principal = New-ScheduledTaskPrincipal `
        -UserId "SYSTEM" `
        -LogonType ServiceAccount `
        -RunLevel Highest

    Register-ScheduledTask `
        -TaskName $ServerTaskName `
        -Action $ServerAction `
        -Trigger $ServerTrigger `
        -Settings $ServerSettings `
        -Principal $Principal `
        -Force | Out-Null

    Write-Host "[3/4] Registering daily 9:00 PM auto-backup task '$BackupTaskName'..."
    $BackupAction = New-ScheduledTaskAction `
        -Execute $PythonW `
        -Argument "`"$BackupScript`" backup --prune 30" `
        -WorkingDirectory $ProjectRoot
    $BackupTrigger = New-ScheduledTaskTrigger -Daily -At 9:00PM
    $BackupSettings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable

    Register-ScheduledTask `
        -TaskName $BackupTaskName `
        -Action $BackupAction `
        -Trigger $BackupTrigger `
        -Settings $BackupSettings `
        -Principal $Principal `
        -Force | Out-Null

    Write-Host "[4/4] Starting background server on port $Port..."
    & $Python (Join-Path $ProjectRoot "scripts\office_setup.py") --is-running *> $null
    if ($LASTEXITCODE -ne 0) {
        Start-ScheduledTask -TaskName $ServerTaskName
        Start-Sleep -Seconds 2
    } else {
        Write-Host "Server is already running on port $Port."
    }

    & $Python $Launcher --show-urls
} catch {
    Write-Host ""
    Write-Host "[ERROR] Setup failed: $_" -ForegroundColor Red
    if ($PauseOnError) {
        Read-Host "Press Enter to close"
    }
    exit 1
}

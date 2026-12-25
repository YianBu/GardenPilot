# Enable scheduled wake from sleep/hibernate for GardenPilot.
# Run as administrator. Writes a transcript to logs\wake_setup.log.
param(
    [string]$ProjectDir = (Split-Path -Parent $PSScriptRoot),
    [string]$VenvPython = (Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) ".venv\Scripts\python.exe"),
    [string]$LogPath = (Join-Path (Split-Path -Parent $PSScriptRoot) "logs\wake_setup.log")
)
$ErrorActionPreference = "Continue"
$logDir = Split-Path -Parent $LogPath
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
Start-Transcript -Path $LogPath -Force | Out-Null
try {
    "=== GardenPilot wake/power setup $(Get-Date -Format o) ==="
    "IsAdmin=$(([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator))"

    "--- powercfg ---"
    & powercfg /hibernate on 2>&1 | ForEach-Object { "hibernate: $_" }
    & powercfg /SETACVALUEINDEX SCHEME_CURRENT SUB_SLEEP RTCWAKE 1 2>&1 | ForEach-Object { "RTCWAKE: $_" }
    "RTCWAKE exit=$LASTEXITCODE"
    # 0e796bdb... = Require a password on wakeup -> 0 = No (resume straight to desktop, no lock screen)
    & powercfg /SETACVALUEINDEX SCHEME_CURRENT fea3413e-7e05-4911-9a71-700331f1c294 0e796bdb-100d-47d6-a2d5-f7d2daa51f51 0 2>&1 | ForEach-Object { "CONSOLELOCK: $_" }
    "CONSOLELOCK AC exit=$LASTEXITCODE"
    & powercfg /SETDCVALUEINDEX SCHEME_CURRENT fea3413e-7e05-4911-9a71-700331f1c294 0e796bdb-100d-47d6-a2d5-f7d2daa51f51 0 2>&1 | ForEach-Object { "CONSOLELOCK: $_" }
    "CONSOLELOCK DC exit=$LASTEXITCODE"
    & powercfg /SETACTIVE SCHEME_CURRENT 2>&1 | Out-Null
    & powercfg /q SCHEME_CURRENT SUB_SLEEP RTCWAKE 2>&1 | ForEach-Object { "RTCWAKE cfg: $_" }

    "--- ShowHibernateOption ---"
    $fly = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\FlyoutMenuSettings"
    if (-not (Test-Path $fly)) { New-Item -Path $fly -Force | Out-Null }
    New-ItemProperty -Path $fly -Name ShowHibernateOption -PropertyType DWord -Value 1 -Force | Out-Null
    "ShowHibernateOption=$((Get-ItemProperty $fly).ShowHibernateOption)"

    "--- wake task ---"
    Push-Location $ProjectDir
    $py = @'
from datetime import datetime
from garden_pilot.plans import load_plans, load_one_off_plans
from garden_pilot.scheduler import TaskScheduler, WAKE_TASK_NAME

plans = load_plans()
one_offs = load_one_off_plans()
today = datetime.now().date().isoformat()
entries = [p.time_text for p in plans if p.enabled and p.active_task_keys]
entries.extend(o.time_text for o in one_offs if str(o.date_text) >= today)
print("entries=", entries)
sched = TaskScheduler()
ok = sched.sync_wake_task(entries, enabled=True, wake_to_run=True)
print("sync_wake_task=", ok)
task = sched._folder().GetTask(WAKE_TASK_NAME)
print("task_enabled=", bool(task.Enabled), "WakeToRun=", bool(task.Definition.Settings.WakeToRun))
'@
    & $VenvPython -c $py 2>&1 | ForEach-Object { "py: $_" }
    "python exit=$LASTEXITCODE"
    Pop-Location

    "--- armed wake timers ---"
    & powercfg /waketimers 2>&1 | ForEach-Object { "waketimer: $_" }

    "--- console lock registry ---"
    $scheme = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
    $cl = "HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes\$scheme\fea3413e-7e05-4911-9a71-700331f1c294\0e796bdb-100d-47d6-a2d5-f7d2daa51f51"
    if (Test-Path $cl) {
        $v = Get-ItemProperty $cl
        "CONSOLELOCK AC=$($v.ACSettingIndex) DC=$($v.DCSettingIndex)"
    } else {
        "CONSOLELOCK key missing"
    }
} catch {
    "ERROR: $_"
} finally {
    "=== done ==="
    Stop-Transcript | Out-Null
}
exit 0

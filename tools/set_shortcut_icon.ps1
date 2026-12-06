# Point the existing GardenPilot desktop and Start Menu shortcuts at the
# freshly rendered assets/icon.ico, then refresh the Explorer icon cache.

$ErrorActionPreference = "Stop"

$repo = Split-Path -Parent $PSScriptRoot
$icon = Join-Path $repo "assets\icon.ico"
if (-not (Test-Path -LiteralPath $icon)) {
    throw "Missing icon: $icon. Run tools/make_icon.py first."
}

$desktop = [Environment]::GetFolderPath("Desktop")
$programs = [Environment]::GetFolderPath("Programs")
$shortcuts = @(
    (Join-Path $desktop "GardenPilot.lnk"),
    (Join-Path $programs "GardenPilot.lnk")
)

$shell = New-Object -ComObject WScript.Shell
foreach ($path in $shortcuts) {
    if (Test-Path -LiteralPath $path) {
        $shortcut = $shell.CreateShortcut($path)
        $shortcut.IconLocation = "$icon,0"
        $shortcut.Save()
        Write-Host "Updated $path"
    }
}

ie4uinit.exe -show
try { ie4uinit.exe -ClearIconCache } catch { }

Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class GardenPilotShellNotify {
    [DllImport("shell32.dll")]
    public static extern void SHChangeNotify(int eventId, int flags, IntPtr item1, IntPtr item2);
}
"@
[GardenPilotShellNotify]::SHChangeNotify(0x08000000, 0x1000, [IntPtr]::Zero, [IntPtr]::Zero)

Write-Host "Done. Icon: $icon"

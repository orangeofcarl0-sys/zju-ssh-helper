#Requires -Version 5.1
# Create the station desktop shortcut for the labops panel.
#
# The panel is a local web app (127.0.0.1:8765); the shortcut opens it in the
# default browser and uses the labops terminal icon. Run it as the interactive
# desktop user, not as SYSTEM.
#
# Usage:
#   powershell -File install-labops-shortcut.ps1
#   powershell -File install-labops-shortcut.ps1 -DesktopPath "<desktop path>"
param(
    [string]$DesktopPath = [Environment]::GetFolderPath("Desktop"),
    [string]$Url = "http://127.0.0.1:8765/",
    [string]$IconSource = "",
    [string]$IconTarget = ""
)

$ErrorActionPreference = "Stop"

if (-not $IconSource) {
    $IconSource = Join-Path $PSScriptRoot "assets\labops.ico"
}
if (-not (Test-Path -LiteralPath $IconSource)) {
    throw ("icon not found: " + $IconSource)
}
if (-not $IconTarget) {
    $IconTarget = Join-Path $env:LOCALAPPDATA "labops\labops.ico"
}
if (-not (Test-Path -LiteralPath $DesktopPath)) {
    throw ("desktop not found: " + $DesktopPath)
}

$iconDir = Split-Path -Parent $IconTarget
New-Item -ItemType Directory -Force -Path $iconDir | Out-Null
Copy-Item -LiteralPath $IconSource -Destination $IconTarget -Force

$shortcutPath = Join-Path $DesktopPath "labops 运维控制台.lnk"
$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($shortcutPath)
$shortcut.TargetPath = Join-Path $env:WINDIR "explorer.exe"
$shortcut.Arguments = $Url
$shortcut.WorkingDirectory = $env:WINDIR
$shortcut.IconLocation = ($IconTarget + ",0")
$shortcut.Description = "labops 站侧运维控制台（受控执行）"
$shortcut.WindowStyle = 1
$shortcut.Save()

$check = $wsh.CreateShortcut($shortcutPath)
if (-not (Test-Path -LiteralPath $shortcutPath)) {
    throw ("shortcut was not created: " + $shortcutPath)
}
if ($check.TargetPath -ne (Join-Path $env:WINDIR "explorer.exe")) {
    throw ("unexpected target: " + $check.TargetPath)
}

# Best-effort: refresh the shell icon cache so Explorer does not show a blank icon.
try { & "$env:WINDIR\System32\ie4uinit.exe" -show | Out-Null } catch { }

[pscustomobject]@{
    ok = $true
    shortcut = $shortcutPath
    target = $check.TargetPath
    arguments = $check.Arguments
    icon = $check.IconLocation
    icon_file = $IconTarget
} | ConvertTo-Json -Compress

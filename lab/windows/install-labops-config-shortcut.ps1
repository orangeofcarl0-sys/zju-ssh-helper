#Requires -Version 5.1
# Create a desktop shortcut that opens the ACL-protected labops config in
# elevated Notepad. The shortcut's launcher requests UAC, then runs
# open-labops-config.ps1 with an Administrator token.
#
# Run this elevated: the helper must live in an Administrators-owned directory
# so a non-elevated process cannot replace it before the shortcut elevates.
param(
    [string]$DesktopPath = [Environment]::GetFolderPath("Desktop"),
    [string]$StateDir = "C:\ProgramData\lab\labops",
    [string]$HelperDir = "C:\ProgramData\LabOpsAdmin",
    [string]$HelperSource = "",
    [string]$IconSource = "",
    [string]$IconTarget = ""
)

$ErrorActionPreference = "Stop"

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "请以管理员身份运行：helper 必须放在管理员可写、普通用户只读的目录。"
}

if (-not $HelperSource) {
    $HelperSource = Join-Path $PSScriptRoot "open-labops-config.ps1"
}
if (-not $IconSource) {
    $IconSource = Join-Path $PSScriptRoot "assets\labops-config.ico"
}
if (-not (Test-Path -LiteralPath $HelperSource)) {
    throw ("helper not found: " + $HelperSource)
}
if (-not (Test-Path -LiteralPath $IconSource)) {
    throw ("icon not found: " + $IconSource)
}
if (-not (Test-Path -LiteralPath $DesktopPath)) {
    throw ("desktop not found: " + $DesktopPath)
}

New-Item -ItemType Directory -Force -Path $HelperDir | Out-Null
& "$env:WINDIR\System32\icacls.exe" $HelperDir /inheritance:r /grant:r "BUILTIN\Administrators:(OI)(CI)F" "NT AUTHORITY\SYSTEM:(OI)(CI)F" "BUILTIN\Users:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw ("icacls failed for " + $HelperDir)
}
& "$env:WINDIR\System32\icacls.exe" $HelperDir /setowner "BUILTIN\Administrators" | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw ("setowner failed for " + $HelperDir)
}

$helper = Join-Path $HelperDir "open-labops-config.ps1"
Copy-Item -LiteralPath $HelperSource -Destination $helper -Force

# Remove the old location, which inherited write access for the desktop user.
$legacy = Join-Path $StateDir "open-labops-config.ps1"
if ((Test-Path -LiteralPath $legacy) -and ($legacy -ne $helper)) {
    Remove-Item -LiteralPath $legacy -Force
}

if (-not $IconTarget) {
    $IconTarget = Join-Path $env:LOCALAPPDATA "labops\labops-config.ico"
}
$iconDir = Split-Path -Parent $IconTarget
New-Item -ItemType Directory -Force -Path $iconDir | Out-Null
Copy-Item -LiteralPath $IconSource -Destination $IconTarget -Force

# Encode the launcher so quotes in the helper path cannot break .lnk arguments.
$launcher = "Start-Process powershell.exe -Verb RunAs -ArgumentList '-NoProfile','-WindowStyle','Hidden','-ExecutionPolicy','Bypass','-File','" + $helper + "'"
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($launcher))
$arguments = "-NoProfile -WindowStyle Hidden -EncodedCommand " + $encoded

$shortcutPath = Join-Path $DesktopPath "labops 配置（管理员）.lnk"
$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($shortcutPath)
$shortcut.TargetPath = Join-Path $env:WINDIR "System32\WindowsPowerShell\v1.0\powershell.exe"
$shortcut.Arguments = $arguments
$shortcut.WorkingDirectory = $env:WINDIR
$shortcut.IconLocation = ($IconTarget + ",0")
$shortcut.Description = "以管理员身份打开 labops config.json（含访问令牌）"
$shortcut.WindowStyle = 1
$shortcut.Save()

$check = $wsh.CreateShortcut($shortcutPath)
if (-not (Test-Path -LiteralPath $shortcutPath)) {
    throw ("shortcut was not created: " + $shortcutPath)
}
if ($check.Arguments -ne $arguments) {
    throw "shortcut arguments were not saved as expected"
}

try { & "$env:WINDIR\System32\ie4uinit.exe" -show | Out-Null } catch { }

[pscustomobject]@{
    ok = $true
    shortcut = $shortcutPath
    target = $check.TargetPath
    icon = $check.IconLocation
    helper = $helper
    helper_dir = $HelperDir
    icon_file = $IconTarget
} | ConvertTo-Json -Compress

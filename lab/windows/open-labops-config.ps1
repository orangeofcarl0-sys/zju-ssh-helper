#Requires -Version 5.1
#Requires -RunAsAdministrator
# Open the ACL-protected labops config in Notepad, elevated.
#
# This is the target of the desktop "labops 配置（管理员）" shortcut. The
# shortcut self-elevates first, so this script always sees an Administrator
# token and can read %ProgramData%\lab\labops\config.json.
param(
    [string]$ConfigPath = "C:\ProgramData\lab\labops\config.json"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path -LiteralPath $ConfigPath)) {
    throw ("config not found: " + $ConfigPath)
}

$notepad = Join-Path $env:WINDIR "notepad.exe"
Start-Process -FilePath $notepad -ArgumentList ('"' + $ConfigPath + '"')

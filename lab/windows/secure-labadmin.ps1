#Requires -RunAsAdministrator
<#
.SYNOPSIS
  Contain the existing local administrator `labadmin`:
  set a strong random password, seal it with DPAPI, and hide it from the
  logon screen.

.DESCRIPTION
  P0 found `labadmin` enabled, in Administrators, with "password not
  required" and visible on the logon screen.  This script is prepared but
  should be run deliberately (and only after checking no automation uses
  the account).

  It does NOT delete the account and does NOT change its group membership.
  Network/RDP logon denial is a P2 follow-up (secedit/LsaAddAccountRights).

  Run:
    powershell -NoProfile -ExecutionPolicy Bypass -File windows\secure-labadmin.ps1
  Or hide only:
    ... -HideOnly
#>
param(
    [string]$LabHome = "C:\ProgramData\lab",
    [switch]$HideOnly
)

$ErrorActionPreference = "Stop"
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$p = New-Object Security.Principal.WindowsPrincipal($id)
if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "请以管理员身份运行。"
}

$user = Get-LocalUser -Name labadmin -ErrorAction SilentlyContinue
if (-not $user) { throw "找不到本地账户 labadmin。" }

$secretDir = Join-Path $LabHome "secrets"
New-Item -ItemType Directory -Force -Path $secretDir | Out-Null
$secretFile = Join-Path $secretDir "labadmin.dpapi"

if (-not $HideOnly) {
    Add-Type -AssemblyName System.Security
    $bytes = New-Object byte[] 48
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $pw = [Convert]::ToBase64String($bytes)
    $secure = ConvertTo-SecureString $pw -AsPlainText -Force
    # This Windows build's Set-LocalUser has no -PasswordRequired; use
    # `net user /passwordreq:yes` to clear the "password not required" flag.
    Set-LocalUser -Name "labadmin" -Password $secure
    & net.exe user labadmin /passwordreq:yes | Out-Null
    $entropy = [Text.Encoding]::UTF8.GetBytes("lab-orchestrator")
    $enc = [Security.Cryptography.ProtectedData]::Protect(
        [Text.Encoding]::UTF8.GetBytes($pw), $entropy, 'LocalMachine')
    [IO.File]::WriteAllBytes($secretFile, $enc)
    & icacls.exe $secretFile /inheritance:r /grant:r "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" | Out-Null
    Write-Host "[i] set a random password for labadmin; sealed at $secretFile"
}

# Hide from the logon screen.  The account remains usable from the console
# (e.g. Ctrl+Alt+Del -> switch user -> type the name) and by administrators.
$regPath = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList"
if (-not (Test-Path $regPath)) { New-Item -Path $regPath -Force | Out-Null }
New-ItemProperty -Path $regPath -Name "labadmin" -Value 0 -PropertyType DWord -Force | Out-Null
Write-Host "[i] labadmin hidden from the logon screen"

Write-Host ""
Write-Host "== current state =="
net user labadmin
Write-Host ""
Write-Host "提醒：本脚本未拒绝网络/RDP 登录；P2 再补 secedit 登录权限制。"
Write-Host "如果确认无人使用该账户，最终应 Disable-LocalUser 或删除。"

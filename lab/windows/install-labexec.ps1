#Requires -RunAsAdministrator
<#
.SYNOPSIS
  Create the non-admin `labrunner` account, install lab-exec, and register
  the LAB-Executor scheduled task.

.DESCRIPTION
  Run as Administrator on the workstation (user `a`).  This script does NOT
  modify Linux accounts; after it prints the labrunner public key, install
  that key on the WSL side with deploy/install-wsl.sh --labexec-pubkey.

  The labrunner password is random and sealed with DPAPI (LocalMachine) in
  C:\ProgramData\lab\secrets\labrunner.dpapi.  The scheduled task uses it
  to log on at boot; it is never printed or passed on a command line.
#>
param(
    [string]$SourceDir = $PSScriptRoot,
    [string]$LabHome = "C:\ProgramData\lab",
    [string]$WslHost = "127.0.0.1",
    [int]$WslPort = 2222,
    [switch]$Start
)

$ErrorActionPreference = "Stop"

function Require-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "请以管理员身份运行（右键 PowerShell -> 以管理员身份运行）。"
    }
}
Require-Admin

$sshKeygen = Join-Path $env:WINDIR "System32\OpenSSH\ssh-keygen.exe"
$sshKeyscan = Join-Path $env:WINDIR "System32\OpenSSH\ssh-keyscan.exe"
$sshExe = Join-Path $env:WINDIR "System32\OpenSSH\ssh.exe"
foreach ($p in @($sshKeygen, $sshKeyscan, $sshExe)) {
    if (-not (Test-Path $p)) { throw "缺少 Windows OpenSSH 组件: $p" }
}
foreach ($f in @("lab-exec.ps1", "LabExecNative.cs")) {
    if (-not (Test-Path (Join-Path $SourceDir $f))) { throw "源码缺少 $f（SourceDir=$SourceDir）" }
}

$dirs = @($LabHome, "$LabHome\ssh", "$LabHome\logs", "$LabHome\jobs", "$LabHome\secrets")
foreach ($d in $dirs) { New-Item -ItemType Directory -Force -Path $d | Out-Null }

# --- labrunner account -------------------------------------------------------
$userName = "labrunner"
$secretFile = Join-Path $LabHome "secrets\labrunner.dpapi"
$user = Get-LocalUser -Name $userName -ErrorAction SilentlyContinue
Add-Type -AssemblyName System.Security
$entropy = [Text.Encoding]::UTF8.GetBytes("lab-orchestrator")

function Unprotect-Secret([string]$Path) {
    $enc = [IO.File]::ReadAllBytes($Path)
    $raw = [Security.Cryptography.ProtectedData]::Unprotect($enc, $entropy, 'LocalMachine')
    return [Text.Encoding]::UTF8.GetString($raw)
}

function Protect-Secret([string]$Plain, [string]$Path) {
    $raw = [Text.Encoding]::UTF8.GetBytes($Plain)
    $enc = [Security.Cryptography.ProtectedData]::Protect($raw, $entropy, 'LocalMachine')
    [IO.File]::WriteAllBytes($Path, $enc)
}

if (-not $user) {
    $bytes = New-Object byte[] 48
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $pw = [Convert]::ToBase64String($bytes)
    $secure = ConvertTo-SecureString $pw -AsPlainText -Force
    New-LocalUser -Name $userName -Password $secure -Description "Lab job executor (non-admin)" `
        -PasswordNeverExpires -AccountNeverExpires -UserMayNotChangePassword | Out-Null
    Protect-Secret $pw $secretFile
    Write-Host "[i] created local user $userName"
} else {
    if (Test-Path $secretFile) {
        $pw = Unprotect-Secret $secretFile
        Write-Host "[i] $userName exists; using sealed password"
    } else {
        $bytes = New-Object byte[] 48
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $pw = [Convert]::ToBase64String($bytes)
        $secure = ConvertTo-SecureString $pw -AsPlainText -Force
        Set-LocalUser -Name $userName -Password $secure
        Protect-Secret $pw $secretFile
        Write-Host "[!] $userName existed without sealed password; password reset and sealed"
    }
}

# New-LocalUser can leave "password not required" set.  Clear it and ensure
# the account is in Users (some images do not add it automatically).
& net.exe user $userName /passwordreq:yes | Out-Null
Add-LocalGroupMember -Group "Users" -Member $userName -ErrorAction SilentlyContinue

# labrunner is deliberately NOT added to Administrators.  It is a normal
# member of Users by default.
$admins = (Get-LocalGroupMember -Group "Administrators" | ForEach-Object { $_.Name })
if ($admins -match "labrunner") { throw "labrunner 不应在 Administrators 组，请先移除。" }

# --- ACLs --------------------------------------------------------------------
$aclArgs = @(
    "$LabHome", "/inheritance:r",
    "/grant:r", "BUILTIN\Administrators:(OI)(CI)F",
    "/grant:r", "NT AUTHORITY\SYSTEM:(OI)(CI)F",
    "/grant:r", "${userName}:(OI)(CI)M",
    "/grant:r", "a:(OI)(CI)F"
)
& icacls.exe @aclArgs | Out-Null

# Anaconda envs live under a's profile; labrunner needs traverse on the
# profile/.conda and read/execute on the envs tree (lstm_env etc.).
$condaEnvs = "C:\Users\<ADMIN_USER>\.conda\envs"
if (Test-Path $condaEnvs) {
    & icacls.exe "C:\Users\<ADMIN_USER>" /grant "${userName}:(X)" | Out-Null
    & icacls.exe "C:\Users\<ADMIN_USER>\.conda" /grant "${userName}:(X)" | Out-Null
    & icacls.exe $condaEnvs /grant "${userName}:(OI)(CI)RX" /T | Out-Null
    Write-Host "[i] granted $userName read/execute on $condaEnvs"
}

# Secret is admin-only.
& icacls.exe $secretFile /inheritance:r /grant:r "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" | Out-Null

# --- install scripts ---------------------------------------------------------
Copy-Item (Join-Path $SourceDir "lab-exec.ps1") $LabHome -Force
Copy-Item (Join-Path $SourceDir "lab-exec-launcher.ps1") $LabHome -Force
Copy-Item (Join-Path $SourceDir "LabExecNative.cs") $LabHome -Force

# --- SSH key -----------------------------------------------------------------
$keyPath = Join-Path $LabHome "ssh\labexec_ed25519"
if (-not (Test-Path $keyPath)) {
    # Use Start-Process so the empty -N argument survives as `-N ""`.
    # PowerShell's native argument passing can drop empty strings.
    $keyArgs = @('-t', 'ed25519', '-N', '""', '-f', $keyPath, '-C', "labrunner@$env:COMPUTERNAME")
    $kp = Start-Process -FilePath $sshKeygen -ArgumentList $keyArgs -NoNewWindow -Wait -PassThru
    if ($kp.ExitCode -ne 0) { throw "ssh-keygen 失败（exit $($kp.ExitCode)）" }
    Write-Host "[i] generated $keyPath"
}
# OpenSSH rejects a private key that any non-owner can read.  The file is
# created by the admin account, so change the owner and strip inherited
# entries (notably `a`, which the parent folder grants).
& icacls.exe $keyPath /setowner $userName | Out-Null
& icacls.exe $keyPath /inheritance:r /grant:r "${userName}:F" "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" | Out-Null
& icacls.exe $keyPath /remove:g "a" | Out-Null
& icacls.exe "$keyPath.pub" /inheritance:r /grant:r "${userName}:R" "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" | Out-Null

$knownHosts = Join-Path $LabHome "ssh\known_hosts"
$seedKnownHosts = Join-Path $SourceDir "known_hosts"
if ((Test-Path $seedKnownHosts) -and (-not (Test-Path $knownHosts) -or (Get-Item $knownHosts).Length -eq 0)) {
    Copy-Item -LiteralPath $seedKnownHosts -Destination $knownHosts -Force
    Write-Host "[i] seeded known_hosts from $seedKnownHosts"
}
if (-not (Test-Path $knownHosts) -or (Get-Item $knownHosts).Length -eq 0) {
    # PS 5.1 + ErrorActionPreference=Stop turns ssh-keyscan's stderr banner
    # into a terminating NativeCommandError.  Redirect through files instead.
    $ksOut = Join-Path $LabHome "ssh\known_hosts.tmp"
    $ksErr = Join-Path $LabHome "ssh\keyscan.err"
    $ks = Start-Process -FilePath $sshKeyscan -ArgumentList @("-p", "$WslPort", $WslHost) `
        -RedirectStandardOutput $ksOut -RedirectStandardError $ksErr -NoNewWindow -Wait -PassThru
    if ($ks.ExitCode -eq 0 -and (Test-Path $ksOut) -and (Get-Item $ksOut).Length -gt 0) {
        Move-Item -LiteralPath $ksOut -Destination $knownHosts -Force
    } else {
        Write-Warning ("ssh-keyscan 没有拿到主机公钥（exit " + $ks.ExitCode + "）；请确认 WSL sshd 在 ${WslHost}:${WslPort} 监听。")
    }
    Remove-Item -LiteralPath $ksErr -Force -ErrorAction SilentlyContinue
}

# --- scheduled task ----------------------------------------------------------
$arg = '-NoProfile -ExecutionPolicy Bypass -File "{0}\lab-exec-launcher.ps1"' -f $LabHome
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -DontStopOnIdleEnd -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650)

# -Principal cannot be combined with -Password (ambiguous parameter set).
# The -User/-Password set is what gives the task network logon (needed for
# the SSH tunnel); S4U would not be able to reach localhost:2222.
Register-ScheduledTask -TaskName "LAB-Executor" -Action $action -Trigger $trigger `
    -User "$env:COMPUTERNAME\$userName" -Password $pw -RunLevel Limited `
    -Settings $settings -Force | Out-Null
Write-Host "[i] registered scheduled task LAB-Executor (RunLevel Limited, user $userName)"

# Task Scheduler runs "whether user is logged on or not" via a batch logon.
# A plain local user does not have SeBatchLogonRight; without it the task is
# accepted by schtasks /run but never actually starts.
$grant = Join-Path $SourceDir "grant-batch-logon.ps1"
if (Test-Path $grant) {
    try { & $grant -User $userName } catch { Write-Warning ("grant-batch-logon: " + $_.Exception.Message) }
} else {
    Write-Warning "缺少 grant-batch-logon.ps1；请手动授予 labrunner SeBatchLogonRight，否则 LAB-Executor 不会启动。"
}

if ($Start) {
    Start-ScheduledTask -TaskName "LAB-Executor"
    Write-Host "[i] started LAB-Executor"
}

Write-Host ""
Write-Host "== labrunner public key =="
Get-Content "$keyPath.pub"
Write-Host ""
Write-Host "下一步："
Write-Host "  1) 把上面这行公钥保存为 labrunner.pub，传回 WSL。"
Write-Host "  2) sudo -n bash deploy/install-wsl.sh --labexec-pubkey /path/labrunner.pub"
Write-Host "  3) 确认 WSL 侧 /run/labd/labd.sock 与 labd-exec-tcp 正常后：Start-ScheduledTask LAB-Executor"
Write-Host "  4) 先在测试库上跑一次 python 作业，再禁用旧的 LAB-JobWorker。"

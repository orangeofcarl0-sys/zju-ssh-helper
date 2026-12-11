# 不用 #Requires -RunAsAdministrator：它会在脚本开始前就拒绝执行，连只读的 -Plan 都跑不了。
# 管理员检查在 param 之后手工做，且位于 -Plan 分支之后（见下方 Require-Admin）。
<#
.SYNOPSIS
  Create the non-admin `labrunner` account, install lab-exec, and register
  the LAB-Executor scheduled task.

.DESCRIPTION
  Run as Administrator on the workstation.  This script does NOT modify
  Linux accounts; after it prints the labrunner public key, install that key
  on the WSL side with deploy/install-wsl.sh --labexec-pubkey.

  The labrunner password is random and sealed with DPAPI (LocalMachine) in
  C:\ProgramData\lab\secrets\labrunner.dpapi.  The scheduled task uses it
  to log on at boot; it is never printed or passed on a command line.
#>
param(
    [string]$SourceDir = $PSScriptRoot,
    [string]$LabHome = "C:\ProgramData\lab",
    [string]$WslHost = "127.0.0.1",
    [int]$WslPort = 2222,
    # 这台机器的管理员账户名（ACL 授权用）。硬编码 "a" 时换台机器直接装不上。
    [string]$AdminUser = $env:USERNAME,
    # conda envs 实际位置；默认取当前用户的 %USERPROFILE%\.conda\envs。
    [string]$CondaEnvs = "",
    [switch]$Start,
    # 只打印将要写入的路径/ACL/任务，不改系统。
    [switch]$Plan,
    # 停任务并注销（保留账户、目录、密钥，避免误删数据）。
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

function Require-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "请以管理员身份运行（右键 PowerShell -> 以管理员身份运行）。"
    }
}

$sshKeygen = Join-Path $env:WINDIR "System32\OpenSSH\ssh-keygen.exe"
$sshKeyscan = Join-Path $env:WINDIR "System32\OpenSSH\ssh-keyscan.exe"
$sshExe = Join-Path $env:WINDIR "System32\OpenSSH\ssh.exe"
foreach ($p in @($sshKeygen, $sshKeyscan, $sshExe)) {
    if (-not (Test-Path $p)) { throw "缺少 Windows OpenSSH 组件: $p" }
}
foreach ($f in @("lab-exec.ps1", "lab-exec-launcher.ps1", "LabExecNative.cs")) {
    if (-not (Test-Path (Join-Path $SourceDir $f))) { throw "源码缺少 $f（SourceDir=$SourceDir）" }
}

if ($Uninstall) {
    Require-Admin
    $t = Get-ScheduledTask -TaskName "LAB-Executor" -ErrorAction SilentlyContinue
    if ($t) {
        Stop-ScheduledTask -TaskName "LAB-Executor" -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName "LAB-Executor" -Confirm:$false
        Write-Host "[i] stopped and removed scheduled task LAB-Executor"
    } else {
        Write-Host "[i] scheduled task LAB-Executor not found"
    }
    Write-Host "保留（需手动清理）：本地账户 labrunner、$LabHome、SSH 密钥、DPAPI 密文"
    exit 0
}

$condaDefault = if ($CondaEnvs) { $CondaEnvs } else { Join-Path $env:USERPROFILE ".conda\envs" }
if ($Plan) {
    $planConfig = [PSCustomObject]@{
        lab_home  = $LabHome
        wsl_host  = $WslHost
        wsl_port  = $WslPort
        ssh_user  = "labexec"
        worker_id = "$env:COMPUTERNAME-labrunner"
        ssh_exe   = "$env:WINDIR\System32\OpenSSH\ssh.exe"
    } | ConvertTo-Json
    Write-Host "[plan] LabHome   = $LabHome"
    Write-Host "[plan] AdminUser = $AdminUser"
    Write-Host "[plan] WSL       = $WslHost`:$WslPort user=labexec"
    Write-Host "[plan] CondaEnvs = $condaDefault"
    Write-Host "[plan] task      = LAB-Executor -> $LabHome\lab-exec-launcher.ps1 (AtStartup + 5min, labrunner, Limited)"
    Write-Host "[plan] interpreter = $env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    Write-Host "[plan] ACL       = labrunner RX on $LabHome; M on $LabHome\jobs,$LabHome\logs; $AdminUser F"
    Write-Host "[plan] $LabHome\lab-exec.json:"
    Write-Host $planConfig
    exit 0
}

# -Plan 是只读的，不需要管理员；其余动作都要。
Require-Admin

$dirs = @($LabHome, "$LabHome\ssh", "$LabHome\logs", "$LabHome\jobs", "$LabHome\secrets", "$LabHome\snapshots")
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
# labrunner gets RX on the install tree (it must read the scripts, not rewrite
# them) and M only on jobs\ and logs\ where the executor actually writes.
# Otherwise any job can overwrite lab-exec.ps1 and change how every later job runs.
$aclArgs = @(
    "$LabHome", "/inheritance:r",
    "/grant:r", "BUILTIN\Administrators:(OI)(CI)F",
    "/grant:r", "NT AUTHORITY\SYSTEM:(OI)(CI)F",
    "/grant:r", "${userName}:(OI)(CI)RX",
    "/grant:r", "${AdminUser}:(OI)(CI)F"
)
& icacls.exe @aclArgs | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置 $LabHome ACL 失败（exit $LASTEXITCODE）" }
foreach ($rw in @("$LabHome\jobs", "$LabHome\logs", "$LabHome\snapshots")) {
    & icacls.exe $rw /grant "${userName}:(OI)(CI)M" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls 设置 $rw ACL 失败（exit $LASTEXITCODE）" }
}

# Runtime config: the executor and the launcher read this instead of hardcoding
# C:\ProgramData\lab / 127.0.0.1:2222, so the installer's flags actually stick.
$execCfg = Join-Path $LabHome "lab-exec.json"
[PSCustomObject]@{
    lab_home  = $LabHome
    wsl_host  = $WslHost
    wsl_port  = $WslPort
    ssh_user  = "labexec"
    worker_id = "$env:COMPUTERNAME-labrunner"
    ssh_exe   = "$env:WINDIR\System32\OpenSSH\ssh.exe"
    snapshot_max_bytes = 5368709120
    snapshot_min_free_bytes = 10737418240
    snapshot_retention_days = 14
    snapshot_max_total_bytes = 21474836480
} | ConvertTo-Json | Set-Content -LiteralPath $execCfg -Encoding UTF8
& icacls.exe $execCfg /inheritance:r /grant:r "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" "${userName}:R" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置 $execCfg ACL 失败（exit $LASTEXITCODE）" }
Write-Host "[i] wrote $execCfg"

# Anaconda envs live under the admin profile; labrunner needs traverse on the
# profile/.conda and read/execute on the envs tree (lstm_env etc.).
$condaEnvs = if ($CondaEnvs) { $CondaEnvs } else { Join-Path $env:USERPROFILE ".conda\envs" }
if (Test-Path $condaEnvs) {
    $profileDir = Split-Path -Parent (Split-Path -Parent $condaEnvs)
    & icacls.exe $profileDir /grant "${userName}:(X)" | Out-Null
    & icacls.exe (Split-Path -Parent $condaEnvs) /grant "${userName}:(X)" | Out-Null
    & icacls.exe $condaEnvs /grant "${userName}:(OI)(CI)RX" /T | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls 授权 $condaEnvs 失败（exit $LASTEXITCODE）" }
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
& icacls.exe $keyPath /remove:g $AdminUser | Out-Null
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
        $fp = (& $sshKeygen -lf $knownHosts) -join '; '
        Write-Host "[i] known_hosts: $fp"
    } else {
        # 只 warn 会让安装"成功"而执行器每 5 秒报错一次；这里直接失败，让问题在安装时暴露。
        $detail = ''
        if (Test-Path $ksErr) { $detail = ([string](Get-Content $ksErr -Raw)).Trim() }
        throw ("ssh-keyscan $WslHost`:$WslPort 失败（exit " + $ks.ExitCode + "）：$detail`n" +
               "先确认 WSL 已启动且 sshd 在 $WslPort 监听；或手动把主机公钥放到 $knownHosts")
    }
    Remove-Item -LiteralPath $ksErr -Force -ErrorAction SilentlyContinue
}

# --- scheduled task ----------------------------------------------------------
$arg = '-NoProfile -ExecutionPolicy Bypass -File "{0}\lab-exec-launcher.ps1"' -f $LabHome
# Pin the interpreter: the task runs as labrunner via a batch logon, where PATH
# may not contain System32 (audit finding).  A bare "powershell.exe" would fail
# with ERROR_FILE_NOT_FOUND.
$psExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
if (-not (Test-Path $psExe)) { throw "找不到 powershell.exe: $psExe" }
$action = New-ScheduledTaskAction -Execute $psExe -Argument $arg
$triggerStartup = New-ScheduledTaskTrigger -AtStartup
# 每 5 分钟补一次：launcher 万一被外部终止（Stop-ScheduledTask 的异步清理、
# 误操作、进程被杀），不用等下一次开机才恢复。IgnoreNew 保证运行中不会起第二个。
$triggerRepeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -DontStopOnIdleEnd -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650)

# Stop-ScheduledTask returns before the process tree is actually gone; starting a
# new instance in that window can get killed together with the old tree (observed:
# task went Ready ~1 min after a stop/start cycle).  Wait for the process to vanish.
$existing = Get-ScheduledTask -TaskName "LAB-Executor" -ErrorAction SilentlyContinue
if ($existing -and $existing.State -eq "Running") {
    Write-Host "[i] stopping the running executor and waiting for it to exit"
    Stop-ScheduledTask -TaskName "LAB-Executor"
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        $alive = Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
                 Where-Object { $_.CommandLine -match 'lab-exec(-launcher)?\.ps1' }
        if (-not $alive) { break }
        Start-Sleep -Milliseconds 500
    }
}

# Orphans: the executor is now a child process, so if its launcher was killed
# earlier, Stop-ScheduledTask cannot reach it.  Kill leftovers explicitly —
# this is a maintenance window, and running old code after an upgrade is worse.
$left = Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'lab-exec(-launcher)?\.ps1' }
foreach ($p in @($left)) {
    if ($p) {
        Write-Host ("[i] killing orphaned executor process " + $p.ProcessId)
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
}
if ($left) { Start-Sleep -Seconds 3 }
$still = Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
         Where-Object { $_.CommandLine -match 'lab-exec(-launcher)?\.ps1' }
if ($still) { throw "仍有执行器进程未退出，先手动结束再重试" }

# -Principal cannot be combined with -Password (ambiguous parameter set).
# The -User/-Password set is what gives the task network logon (needed for
# the SSH tunnel); S4U would not be able to reach localhost:2222.
Register-ScheduledTask -TaskName "LAB-Executor" -Action $action -Trigger @($triggerStartup, $triggerRepeat) `
    -User "$env:COMPUTERNAME\$userName" -Password $pw -RunLevel Limited `
    -Settings $settings -Force | Out-Null
Write-Host "[i] registered scheduled task LAB-Executor (RunLevel Limited, user $userName, 5-min self-heal)"

# Task Scheduler runs "whether user is logged on or not" via a batch logon.
# A plain local user does not have SeBatchLogonRight; without it the task is
# accepted by schtasks /run but never actually starts.
$grant = Join-Path $SourceDir "grant-batch-logon.ps1"
if (Test-Path $grant) {
    # 失败必须中止：没有 SeBatchLogonRight 时任务会"注册成功但永远不启动"，
    # 仅 warn 的话安装看起来是成功的，labd 却永远等不到 worker。
    & $grant -User $userName
    if ($LASTEXITCODE -ne 0) { throw "授予 SeBatchLogonRight 失败（exit $LASTEXITCODE）——LAB-Executor 不会启动" }
} else {
    throw "缺少 grant-batch-logon.ps1；无法授予 labrunner SeBatchLogonRight，LAB-Executor 不会启动。"
}

if ($Start) {
    Start-ScheduledTask -TaskName "LAB-Executor"
    # Start-ScheduledTask is asynchronous: "started" only means the request was
    # accepted.  Wait for State=Running so a failed logon (bad password, missing
    # SeBatchLogonRight) fails the install instead of silently queueing forever.
    $deadline = (Get-Date).AddSeconds(20)
    $state = ""
    while ((Get-Date) -lt $deadline) {
        $state = [string](Get-ScheduledTask -TaskName "LAB-Executor").State
        if ($state -eq "Running") { break }
        Start-Sleep -Milliseconds 500
    }
    if ($state -ne "Running") {
        $info = Get-ScheduledTaskInfo -TaskName "LAB-Executor"
        throw ("LAB-Executor 没有进入 Running（state=$state, lastResult=" + $info.LastTaskResult + "）——查事件日志/账户密码")
    }
    Write-Host "[i] started LAB-Executor (Running)"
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

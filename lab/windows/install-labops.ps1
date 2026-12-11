# labops 宿主服务安装器（Windows）。脚本必须以 UTF-8 BOM 保存（lab/README §8）。
# 不用 #Requires -RunAsAdministrator：-Plan 必须能在非管理员会话里只读运行。
<#
.SYNOPSIS
  Register the LABOPS-Agent scheduled task for the Pi Durable shadow host.

.DESCRIPTION
  Creates a dedicated non-admin account (optional), writes station-side
  config, restricts ACLs, and registers an AtStartup task. The task runs the
  Node host as the service account; provider/reviewer secrets stay in that
  account's environment or the ACL-protected config.json.

  This script never grants administrator rights to the service account and
  never installs an executor.

.PARAMETER Plan
  Print what would change; no system mutation.

.PARAMETER Uninstall
  Stop and remove the task. Keeps the account, state, and config.
#>
param(
    [string]$SourceDir = (Join-Path $PSScriptRoot "..\labops\host"),
    [string]$RepoDir = "",
    [string]$StateDir = "C:\ProgramData\lab\labops",
    [string]$User = "labops-shadow",
    [int]$Port = 8765,
    [string]$NodeExe = "",
    [string]$Model = "",
    [string]$ProviderBaseUrl = "",
    [string]$PythonExe = "",
    [string]$UiToken = "",
    [string]$SetupToken = "",
    [int]$LabdPort = 2222,
    [string]$LabdUser = "labops",
    [switch]$CreateAccount,
    [switch]$Start,
    [switch]$Plan,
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

function Resolve-Node([string]$Candidate) {
    if ($Candidate) {
        if (-not (Test-Path -LiteralPath $Candidate)) { throw "NodeExe 不存在：$Candidate" }
        return (Resolve-Path -LiteralPath $Candidate).Path
    }
    $cmd = Get-Command node.exe -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "找不到 node.exe；用 -NodeExe 指定，或先安装 Node 22+。" }
    return $cmd.Source
}

if (-not $RepoDir) { $RepoDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path }
$SourceDir = (Resolve-Path -LiteralPath $SourceDir).Path
$node = Resolve-Node $NodeExe
$sshKeygen = Join-Path $env:WINDIR "System32\OpenSSH\ssh-keygen.exe"
$sshKeyscan = Join-Path $env:WINDIR "System32\OpenSSH\ssh-keyscan.exe"
$main = Join-Path $SourceDir "src\main.js"
if (-not (Test-Path -LiteralPath $main)) { throw "源码缺少 src\main.js（SourceDir=$SourceDir）" }
if (-not (Test-Path -LiteralPath (Join-Path $SourceDir "node_modules"))) {
    throw "缺少 node_modules；先在 $SourceDir 运行 npm ci"
}
$configPath = Join-Path $StateDir "config.json"
$labHome = Split-Path -Parent $StateDir
$snapshotsDir = Join-Path $labHome "snapshots"

if ($Uninstall) {
    Require-Admin
    $task = Get-ScheduledTask -TaskName "LABOPS-Agent" -ErrorAction SilentlyContinue
    if ($task) {
        Stop-ScheduledTask -TaskName "LABOPS-Agent" -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName "LABOPS-Agent" -Confirm:$false
        Write-Host "[i] stopped and removed scheduled task LABOPS-Agent"
    } else {
        Write-Host "[i] scheduled task LABOPS-Agent not found"
    }
    Write-Host "保留（需手动清理）：账户 $User、$StateDir、config.json、DPAPI 密文"
    exit 0
}

if ($Plan) {
    Write-Host "[plan] host source  = $SourceDir"
    Write-Host "[plan] repo         = $RepoDir"
    Write-Host "[plan] node         = $node"
    Write-Host "[plan] service user = $User (non-admin, batch logon)"
    Write-Host "[plan] state dir    = $StateDir"
    Write-Host "[plan] config       = $configPath"
    Write-Host "[plan] model        = '$Model' (empty: keep existing config)"
    Write-Host "[plan] provider     = '$ProviderBaseUrl' (empty: keep existing config)"
    Write-Host "[plan] gate python  = '$PythonExe' (empty: keep config / default 'python')"
    Write-Host "[plan] UI token     = $(if ($UiToken) { 'provided' } else { 'generate if missing' })"
    Write-Host "[plan] setup token  = $(if ($SetupToken) { 'provided' } else { 'generate if missing' })"
    Write-Host "[plan] labd         = ${LabdUser}@127.0.0.1:$LabdPort (SSH forced bridge)"
    Write-Host "[plan] snapshots    = $snapshotsDir"
    Write-Host "[plan] UI bind      = 127.0.0.1:$Port (loopback only)"
    Write-Host "[plan] task         = LABOPS-Agent -> $node `"$main`" (AtStartup + 5min, Limited, IgnoreNew)"
    Write-Host "[plan] ACL          = $User M on $StateDir; R on config.json; no admin membership"
    exit 0
}

Require-Admin

foreach ($dir in @($StateDir, "$StateDir\inbox", "$StateDir\archive", "$StateDir\rejected", "$StateDir\audit", "$StateDir\secrets")) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}

# --- service account ---------------------------------------------------------
Add-Type -AssemblyName System.Security
$entropy = [Text.Encoding]::UTF8.GetBytes("labops-agent")
$secretFile = Join-Path $StateDir "secrets\$User.dpapi"

function Protect-Secret([string]$Plain, [string]$Path) {
    $raw = [Text.Encoding]::UTF8.GetBytes($Plain)
    $enc = [Security.Cryptography.ProtectedData]::Protect($raw, $entropy, 'LocalMachine')
    [IO.File]::WriteAllBytes($Path, $enc)
}

$account = Get-LocalUser -Name $User -ErrorAction SilentlyContinue
if (-not $account) {
    if (-not $CreateAccount) { throw "账户 $User 不存在；加 -CreateAccount 让安装器创建，或先手动创建。" }
    $bytes = New-Object byte[] 48
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $pw = [Convert]::ToBase64String($bytes)
    $secure = ConvertTo-SecureString $pw -AsPlainText -Force
    New-LocalUser -Name $User -Password $secure -Description "labops shadow agent (non-admin)" `
        -PasswordNeverExpires -AccountNeverExpires -UserMayNotChangePassword | Out-Null
    Protect-Secret $pw $secretFile
    Write-Host "[i] created local user $User"
} else {
    if (-not (Test-Path -LiteralPath $secretFile)) {
        throw "账户 $User 已存在但没有密文 $secretFile；为免重置密码，请手动把密码封存后再运行。"
    }
    $enc = [IO.File]::ReadAllBytes($secretFile)
    $raw = [Security.Cryptography.ProtectedData]::Unprotect($enc, $entropy, 'LocalMachine')
    $pw = [Text.Encoding]::UTF8.GetString($raw)
    Write-Host "[i] $User exists; using sealed password"
}
& net.exe user $User /passwordreq:yes | Out-Null
Add-LocalGroupMember -Group "Users" -Member $User -ErrorAction SilentlyContinue
$admins = (Get-LocalGroupMember -Group "Administrators" | ForEach-Object { $_.Name })
if ($admins -match [regex]::Escape($User)) { throw "$User 不应在 Administrators 组，请先移除。" }

# --- config.json -------------------------------------------------------------
$config = [ordered]@{}
if (Test-Path -LiteralPath $configPath) {
    try { $config = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $config = [ordered]@{} }
}
$config.repo = $RepoDir
$config.ui_bind = "127.0.0.1"
$config.ui_port = $Port
if ($Model) { $config.model = $Model }
if ($ProviderBaseUrl) { $config.provider_base_url = $ProviderBaseUrl }
if ($PythonExe) {
    if (-not (Test-Path -LiteralPath $PythonExe)) { throw "PythonExe 不存在：$PythonExe" }
    $config.gate_python = (Resolve-Path -LiteralPath $PythonExe).Path
}
if (-not $config.model) { throw "缺少模型配置：加 -Model provider/model-id，或先在 $configPath 写 model。" }
if ($UiToken) {
    if ($UiToken.Length -lt 32) { throw "UiToken 至少 32 字符" }
    $config.ui_token = $UiToken
}
if (-not $config.ui_token) {
    $bytes = New-Object byte[] 48
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $config.ui_token = [Convert]::ToBase64String($bytes)
    Write-Host "[i] generated UI token (store it; it will not be printed again):"
    Write-Host "    $($config.ui_token)"
}
if ($SetupToken) {
    if ($SetupToken.Length -lt 24) { throw "SetupToken 至少 24 字符" }
    $config.setup_token = $SetupToken
}
if (-not $config.setup_token) {
    $bytes = New-Object byte[] 48
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $config.setup_token = [Convert]::ToBase64String($bytes)
    Write-Host "[i] generated setup token (one-time; open the setup URL on the station desktop):"
    Write-Host "    $($config.setup_token)"
}
$config.labd_host = "127.0.0.1"
$config.labd_port = $LabdPort
$config.labd_user = $LabdUser
$config.labd_key = Join-Path $StateDir "ssh\labops_ed25519"
$config.labd_known_hosts = Join-Path $StateDir "ssh\known_hosts"
$config.snapshots_dir = $snapshotsDir
$config | ConvertTo-Json | Set-Content -LiteralPath $configPath -Encoding UTF8
& icacls.exe $configPath /inheritance:r /grant:r "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" "${User}:R" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置 config.json ACL 失败（exit $LASTEXITCODE）" }

# --- ACLs --------------------------------------------------------------------
& icacls.exe $StateDir /inheritance:r /grant:r "BUILTIN\Administrators:(OI)(CI)F" "NT AUTHORITY\SYSTEM:(OI)(CI)F" "${User}:(OI)(CI)M" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置 $StateDir ACL 失败（exit $LASTEXITCODE）" }
& icacls.exe $SourceDir /grant "${User}:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置 $SourceDir ACL 失败（exit $LASTEXITCODE）" }
if ($RepoDir -and (Test-Path -LiteralPath $RepoDir)) {
    & icacls.exe $RepoDir /grant "${User}:(OI)(CI)RX" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls 设置 $RepoDir ACL 失败（exit $LASTEXITCODE）" }
}
& icacls.exe $secretFile /inheritance:r /grant:r "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置密文 ACL 失败（exit $LASTEXITCODE）" }
$runtimePath = Join-Path $StateDir "runtime.json"
if (-not (Test-Path -LiteralPath $runtimePath)) {
    "{}" | Set-Content -LiteralPath $runtimePath -Encoding UTF8
}
& icacls.exe $runtimePath /inheritance:r /grant:r "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" "${User}:M" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置 runtime.json ACL 失败（exit $LASTEXITCODE）" }
New-Item -ItemType Directory -Force -Path $snapshotsDir | Out-Null
& icacls.exe $snapshotsDir /grant "${User}:(OI)(CI)RX" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置 snapshots ACL 失败（exit $LASTEXITCODE）" }

# --- labd SSH identity -------------------------------------------------------
$sshDir = Join-Path $StateDir "ssh"
New-Item -ItemType Directory -Force -Path $sshDir | Out-Null
$keyPath = Join-Path $sshDir "labops_ed25519"
if (-not (Test-Path -LiteralPath $keyPath)) {
    $keyArgs = @('-t', 'ed25519', '-N', '""', '-f', $keyPath, '-C', "labops@$env:COMPUTERNAME")
    $kp = Start-Process -FilePath $sshKeygen -ArgumentList $keyArgs -NoNewWindow -Wait -PassThru
    if ($kp.ExitCode -ne 0) { throw "ssh-keygen 失败（exit $($kp.ExitCode)）" }
    Write-Host "[i] generated $keyPath"
}
& icacls.exe $keyPath /inheritance:r /grant:r "${User}:F" "BUILTIN\Administrators:F" "NT AUTHORITY\SYSTEM:F" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "icacls 设置 labd key ACL 失败（exit $LASTEXITCODE）" }
$knownHosts = Join-Path $sshDir "known_hosts"
if (-not (Test-Path -LiteralPath $knownHosts) -or (Get-Item -LiteralPath $knownHosts).Length -eq 0) {
    $oldEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $scan = & $sshKeyscan -p $LabdPort 127.0.0.1 2>$null
    $ErrorActionPreference = $oldEap
    if ($scan) {
        $scan | Set-Content -LiteralPath $knownHosts -Encoding ASCII
        Write-Host "[i] wrote $knownHosts"
    } else {
        Write-Warning "ssh-keyscan 失败；host 启动前需补 $knownHosts"
    }
}
Write-Host ""
Write-Host "== labops WSL public key (install with lab/deploy/install-labops-identity.sh) =="
Get-Content "$keyPath.pub"

# --- scheduled task ----------------------------------------------------------
$action = New-ScheduledTaskAction -Execute $node -Argument "`"$main`"" -WorkingDirectory $SourceDir
$triggerStartup = New-ScheduledTaskTrigger -AtStartup
$triggerRepeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -DontStopOnIdleEnd -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Days 3650)

$existing = Get-ScheduledTask -TaskName "LABOPS-Agent" -ErrorAction SilentlyContinue
if ($existing -and $existing.State -eq "Running") {
    Stop-ScheduledTask -TaskName "LABOPS-Agent"
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        $alive = Get-CimInstance Win32_Process -Filter "Name='node.exe'" -ErrorAction SilentlyContinue |
                 Where-Object { $_.CommandLine -match 'labops\\host\\src\\main\.js' }
        if (-not $alive) { break }
        Start-Sleep -Milliseconds 500
    }
}

Register-ScheduledTask -TaskName "LABOPS-Agent" -Action $action -Trigger @($triggerStartup, $triggerRepeat) `
    -User "$env:COMPUTERNAME\$User" -Password $pw -RunLevel Limited -Settings $settings -Force | Out-Null
Write-Host "[i] registered LABOPS-Agent (RunLevel Limited, user $User, 5-min self-heal)"

$grant = Join-Path $PSScriptRoot "grant-batch-logon.ps1"
if (-not (Test-Path -LiteralPath $grant)) { throw "缺少 grant-batch-logon.ps1；任务不会启动。" }
& $grant -User $User
if ($LASTEXITCODE -ne 0) { throw "授予 SeBatchLogonRight 失败（exit $LASTEXITCODE）——LABOPS-Agent 不会启动" }

if ($Start) {
    Start-ScheduledTask -TaskName "LABOPS-Agent"
    $deadline = (Get-Date).AddSeconds(25)
    $state = ""
    while ((Get-Date) -lt $deadline) {
        $state = [string](Get-ScheduledTask -TaskName "LABOPS-Agent").State
        if ($state -eq "Running") { break }
        Start-Sleep -Milliseconds 500
    }
    if ($state -ne "Running") {
        $info = Get-ScheduledTaskInfo -TaskName "LABOPS-Agent"
        throw ("LABOPS-Agent 没有进入 Running（state=$state, lastResult=" + $info.LastTaskResult + "）——查 host.log")
    }
    Write-Host "[i] started LABOPS-Agent (Running)"
}

Write-Host ""
Write-Host "面板：http://127.0.0.1:$Port （管理员机用 SSH 隧道访问）"
Write-Host "密钥：provider/reviewer 的 API key 不进本脚本；写 config.json 或服务账户环境，ACL 已限制。"

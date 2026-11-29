# provision-workstation.ps1 — 把文档里的"外部前置条件"变成可执行步骤
#
# 目前只做一件事：维护 Windows 上的 2222 端口转发（WSL sshd 的入口）。
# 这是组员能连上工作站的唯一外部入口，以前只写在 docs/ops/LAB-WORKSTATION.md 里，
# WSL 重启换了 IP 就静默失效。
#
# 用法（管理员 PowerShell）：
#   .\provision-workstation.ps1 -Plan          # 只打印将要做什么
#   .\provision-workstation.ps1 -Apply         # 立即设置一次
#   .\provision-workstation.ps1 -InstallTask   # 注册开机自愈任务并立即执行
#   .\provision-workstation.ps1 -Sync          # 任务用：静默刷新，不注册
param(
    [int]$Port = 2222,
    [switch]$Plan,
    [switch]$Apply,
    [switch]$InstallTask,
    [switch]$Sync
)

$ErrorActionPreference = 'Stop'
$logDir = 'C:\ProgramData\lab\logs'
$logFile = Join-Path $logDir 'portproxy.log'

function Write-Log([string]$m) {
    try {
        New-Item -ItemType Directory -Force -Path $logDir | Out-Null
        Add-Content -LiteralPath $logFile -Value ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) -Encoding UTF8
    } catch { }
}

function Require-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw '请以管理员身份运行。'
    }
}

function Get-WslIp([int]$WaitSec = 0) {
    $deadline = (Get-Date).AddSeconds($WaitSec)
    while ($true) {
        try {
            # wsl.exe 把命令输出和告警都写在 stderr（2>$null 会把 IP 一起丢掉），
            # 且可能是 UTF-16/带 NUL。用 cmd /c 合并两路，PowerShell 只看到纯文本，
            # 不会因 $ErrorActionPreference=Stop 把 ErrorRecord 抛进 catch。
            $raw = ((& cmd.exe /c 'wsl.exe -e hostname -I 2>&1') -join ' ') -replace "`0", ''
            $m = [regex]::Match($raw, '\b(\d{1,3}(?:\.\d{1,3}){3})\b')
            if ($m.Success) { return $m.Groups[1].Value }
        } catch { }
        if ((Get-Date) -ge $deadline) { return $null }
        Start-Sleep -Seconds 5
    }
}

function Set-PortProxy([string]$WslIp) {
    # 先删同端口的旧规则，避免 WSL 换 IP 后规则指向死地址。
    & netsh.exe interface portproxy delete v4tov4 listenport=$Port listenaddress=0.0.0.0 2>$null | Out-Null
    & netsh.exe interface portproxy add v4tov4 listenport=$Port listenaddress=0.0.0.0 connectport=$Port connectaddress=$WslIp | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "netsh portproxy 失败（exit $LASTEXITCODE）" }
}

function Get-PortProxy {
    (& netsh.exe interface portproxy show v4tov4) -join "`n"
}

if ($Plan) {
    $ip = Get-WslIp 0
    Write-Host "[plan] 目标: 0.0.0.0:$Port -> ${ip}:$Port (WSL sshd)"
    Write-Host '[plan] 动作: netsh portproxy delete/add v4tov4；注册 ZJU-WSL-PortProxy 开机任务'
    Write-Host '[plan] 当前规则:'
    Write-Host (Get-PortProxy)
    exit 0
}

Require-Admin
$ip = Get-WslIp $(if ($Sync) { 180 } else { 10 })
if (-not $ip) {
    Write-Log 'no WSL IP (WSL not running?)'
    if ($Sync) { exit 1 }
    throw '取不到 WSL IP：先启动 WSL（wsl -e hostname -I）'
}

Set-PortProxy $ip
Write-Log ("portproxy 0.0.0.0:{0} -> {1}:{0}" -f $Port, $ip)
if (-not $Sync) { Write-Host ("[i] portproxy 0.0.0.0:{0} -> {1}:{0}" -f $Port, $ip) }

if ($InstallTask) {
    $self = $MyInvocation.MyCommand.Path
    $arg = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -Sync' -f $self
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName 'ZJU-WSL-PortProxy' -Action $action -Trigger $trigger `
        -User 'SYSTEM' -RunLevel Highest -Settings $settings -Force | Out-Null
    Write-Host '[i] registered scheduled task ZJU-WSL-PortProxy (SYSTEM, AtStartup)'
    Write-Log 'task ZJU-WSL-PortProxy registered'
}

if (-not $Sync) {
    Write-Host ''
    Write-Host '当前端口转发：'
    Write-Host (Get-PortProxy)
}

# apply-wsl-mirrored.ps1 — 把站机 WSL 切到 mirrored 网络，或回滚到 NAT。
#
# 用法（管理员）：
#   .\apply-wsl-mirrored.ps1 -Action Check      # 只读，打印现状
#   .\apply-wsl-mirrored.ps1 -Action Apply      # 维护窗口内切换（自动回滚）
#   .\apply-wsl-mirrored.ps1 -Action Rollback   # 手动回滚
#
# 背景：成员 SSH 落在 WSL sshd（2222），默认 NAT 下 WSL 的 127.0.0.1 到不了
# Windows 面板。mirrored 让 loopback 双向互通。切换时必须停用
# ZJU-WSL-PortProxy（它把 2222 指向 WSL NAT 地址），否则端口冲突。
param(
    [ValidateSet("Check", "Apply", "Rollback", "BootTask")]
    [string]$Action = "Check",
    [int]$ProbePort = 18765,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
$logDir = Join-Path $env:ProgramData "lab\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$log = Join-Path $logDir "wsl-mirrored-$stamp.log"
$stateFile = Join-Path $env:ProgramData "lab\wsl-mirrored.state.json"
$configPath = Join-Path $env:USERPROFILE ".wslconfig"
$portProxyTask = "ZJU-WSL-PortProxy"
$executorTask = "LAB-Executor"

function Log([string]$Message) {
    $line = "[{0}] {1}" -f (Get-Date -Format "s"), $Message
    Write-Host $line
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
}

function Require-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "请以管理员身份运行 -Action $Action。"
    }
}

function Invoke-Native {
    param([scriptblock]$Block)
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { return (& $Block) } finally { $ErrorActionPreference = $old }
}

function Clean-WslOutput($Text) {
    return ([string]$Text -replace "`0", "").Trim()
}

function Get-WslMode {
    try {
        return Clean-WslOutput (Invoke-Native { & wsl.exe -e bash -lc 'wslinfo --networking-mode' 2>$null })
    } catch {
        return "unknown"
    }
}

function Get-LabdStatus {
    try {
        $raw = Clean-WslOutput (Invoke-Native { & wsl.exe -e bash -lc '/opt/lab/bin/labd-client --call status "{}"' 2>$null })
        if (-not $raw) { return $null }
        return $raw | ConvertFrom-Json
    } catch {
        return $null
    }
}

function Get-TailscaleBackend {
    try {
        $parts = Invoke-Native { & tailscale.exe status --json 2>$null }
        $raw = ($parts | Out-String)
        $raw = ($raw -replace "`0", "").Trim()
        if (-not $raw) { return "unknown" }
        $m = [regex]::Match($raw, '"BackendState"\s*:\s*"([^"]+)"')
        if ($m.Success) { return $m.Groups[1].Value }
        return "unknown"
    } catch {
        return "error: $($_.Exception.Message)"
    }
}

function Get-PortProxyText {
    try {
        return Clean-WslOutput (Invoke-Native { & netsh.exe interface portproxy show v4tov4 2>$null })
    } catch {
        return ""
    }
}

function Test-Tcp([string]$HostName, [int]$Port, [int]$TimeoutMs = 3000) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync($HostName, $Port)
        if (-not $task.Wait($TimeoutMs)) { return $false }
        return $client.Connected
    } catch {
        return $false
    } finally {
        $client.Dispose()
    }
}

function Test-MemberPort {
    $lan = Get-DefaultLanIp
    if (-not $lan) { return $null }
    if (Test-Tcp $lan 2222 5000) { return $lan }
    return $null
}

function Test-WslLoopback([int]$Port) {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
    $listener.Start()
    try {
        $probe = @"
import socket, sys
s = socket.socket()
s.settimeout(5)
try:
    s.connect(('127.0.0.1', $Port))
    print('LOOPBACK_OK')
except Exception as exc:
    print('LOOPBACK_FAIL: %s' % exc)
    sys.exit(1)
finally:
    s.close()
"@
        $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($probe))
        $out = Clean-WslOutput (Invoke-Native { & wsl.exe -e bash -lc "echo $encoded | base64 -d | python3" 2>&1 })
        Log "loopback probe: $out"
        return ($out -match "LOOPBACK_OK")
    } finally {
        $listener.Stop()
    }
}

function Get-ConfigText {
    if (Test-Path -LiteralPath $configPath) {
        return [IO.File]::ReadAllText($configPath)
    }
    return ""
}

function Set-MirroredConfig([string]$Text) {
    $lines = @()
    if ($Text) { $lines = $Text -split "`r?`n" }
    $result = New-Object System.Collections.Generic.List[string]
    $inWsl2 = $false
    $foundSection = $false
    $foundKey = $false
    foreach ($line in $lines) {
        if ($line -match '^\s*\[(.+?)\]\s*$') {
            if ($inWsl2 -and -not $foundKey) {
                $result.Add("networkingMode=mirrored")
                $foundKey = $true
            }
            $inWsl2 = ($Matches[1] -eq "wsl2")
            if ($inWsl2) { $foundSection = $true }
            $result.Add($line)
            continue
        }
        if ($inWsl2 -and $line -match '^\s*networkingMode\s*=') {
            $result.Add("networkingMode=mirrored")
            $foundKey = $true
            continue
        }
        $result.Add($line)
    }
    if ($inWsl2 -and -not $foundKey) {
        $result.Add("networkingMode=mirrored")
        $foundKey = $true
    }
    if (-not $foundSection) {
        $result.Insert(0, "networkingMode=mirrored")
        $result.Insert(0, "[wsl2]")
    }
    return (($result -join "`n").TrimEnd() + "`n")
}

function Write-Config([string]$Text) {
    [IO.File]::WriteAllText($configPath, $Text, (New-Object Text.UTF8Encoding($false)))
}

function Get-DefaultDistro {
    $lines = @(Invoke-Native { & wsl.exe --list --quiet 2>$null } | ForEach-Object { Clean-WslOutput $_ })
    foreach ($line in $lines) {
        if ($line) { return $line }
    }
    return ""
}

function Get-DefaultLanIp {
    try {
        $route = Get-NetRoute -DestinationPrefix "0.0.0.0/0" -ErrorAction Stop |
            Sort-Object RouteMetric | Select-Object -First 1
        if (-not $route) { return "" }
        $addr = Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction Stop |
            Where-Object { $_.IPAddress -notmatch '^(127\.|169\.254\.)' } |
            Select-Object -First 1
        if ($addr) { return $addr.IPAddress }
    } catch {
        return ""
    }
    return ""
}

function Wait-WslStopped([int]$Seconds = 30) {
    $distro = Get-DefaultDistro
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        $running = Clean-WslOutput (Invoke-Native { & wsl.exe --list --running 2>$null })
        if ($running -match "没有正在运行|no running|^$") { return $true }
        if ($distro -and ($running -notmatch [regex]::Escape($distro))) {
            Log "target distro $distro stopped (other distros may still run)"
            return $true
        }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Wait-Labd([int]$Seconds = 90) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        $state = Clean-WslOutput (Invoke-Native { & wsl.exe -e bash -lc 'systemctl is-active labd' 2>$null })
        if ($state -eq "active") { return $true }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Save-State($State) {
    $State | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $stateFile -Encoding UTF8
    Log "state -> $stateFile"
}

function Read-State {
    if (-not (Test-Path -LiteralPath $stateFile)) { return $null }
    return Get-Content -LiteralPath $stateFile -Raw -Encoding UTF8 | ConvertFrom-Json
}

function Show-Current {
    Log "user            = $env:USERNAME"
    Log "wsl mode        = $(Get-WslMode)"
    Log "wslconfig       = $configPath (exists=$(Test-Path -LiteralPath $configPath))"
    if (Test-Path -LiteralPath $configPath) { Log (Get-ConfigText) }
    Log "portproxy:`n$(Get-PortProxyText)"
    foreach ($taskName in @($portProxyTask, $executorTask)) {
        $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
        if ($task) { Log "task $taskName = $($task.State)" } else { Log "task $taskName = missing" }
    }
    Log "tailscale       = $(Get-TailscaleBackend)"
    $status = Get-LabdStatus
    if ($status) { Log "labd            = queue=$($status.queue) running=$($status.running)" }
    else { Log "labd            = unavailable" }
}

function Assert-Idle {
    $status = Get-LabdStatus
    if (-not $status) { throw "读不到 labd 状态（WSL 未启动？）；先确认站上状态。" }
    if (($status.queue -ne 0) -or ($status.running -ne 0)) {
        throw "站上有作业（queue=$($status.queue) running=$($status.running)）；等空闲或人工确认后再切。"
    }
}

function Restore-PortProxy {
    $task = Get-ScheduledTask -TaskName $portProxyTask -ErrorAction SilentlyContinue
    if ($task) {
        Enable-ScheduledTask -TaskName $portProxyTask | Out-Null
        Start-ScheduledTask -TaskName $portProxyTask
        Start-Sleep -Seconds 3
    }
    if ((Get-PortProxyText) -notmatch "2222") {
        $ip = ""
        for ($i = 0; $i -lt 10 -and -not $ip; $i++) {
            $raw = Clean-WslOutput (Invoke-Native { & wsl.exe -e bash -lc 'hostname -I' 2>$null })
            $m = [regex]::Match($raw, '(?:\d{1,3}\.){3}\d{1,3}')
            if ($m.Success) { $ip = $m.Value } else { Start-Sleep -Seconds 2 }
        }
        if ($ip) {
            Invoke-Native { & netsh.exe interface portproxy delete v4tov4 listenport=2222 listenaddress=0.0.0.0 2>$null } | Out-Null
            Invoke-Native { & netsh.exe interface portproxy add v4tov4 listenport=2222 listenaddress=0.0.0.0 connectport=2222 connectaddress=$ip 2>$null } | Out-Null
            Log "portproxy rebuilt -> $ip"
        } else {
            Log "WARN: 无法取得 WSL IP，2222 需人工恢复"
        }
    } else {
        Log "portproxy task re-enabled; proxy present"
    }
}

function Start-Executor {
    $task = Get-ScheduledTask -TaskName $executorTask -ErrorAction SilentlyContinue
    if ($task) {
        Start-ScheduledTask -TaskName $executorTask
        Start-Sleep -Seconds 5
        Log "executor task = $((Get-ScheduledTask -TaskName $executorTask).State)"
    }
}

function Rollback-Internal([string]$Reason) {
    Log "ROLLBACK: $Reason"
    $state = Read-State
    if ($state -and $state.backup -and (Test-Path -LiteralPath $state.backup)) {
        Copy-Item -LiteralPath $state.backup -Destination $configPath -Force
        Log "restored .wslconfig from $($state.backup)"
    } else {
        Log "no backup; 手动删除 .wslconfig 的 networkingMode 行"
    }
    Invoke-Native { & wsl.exe --shutdown } | Out-Null
    Wait-WslStopped 30 | Out-Null
    Invoke-Native { & wsl.exe -e true 2>$null } | Out-Null
    Wait-Labd 90 | Out-Null
    Restore-PortProxy
    Start-Executor
    Log "post-rollback mode = $(Get-WslMode)"
}

function Install-BootTask {
    $name = "LABOPS-WSL-Boot"
    $wsl = Join-Path $env:SystemRoot "System32\wsl.exe"
    if (-not (Test-Path -LiteralPath $wsl)) { throw "找不到 wsl.exe: $wsl" }
    $action = New-ScheduledTaskAction -Execute $wsl -Argument "-e true"
    $triggerLogon = New-ScheduledTaskTrigger -AtLogOn -User "$env:COMPUTERNAME\$env:USERNAME"
    $triggerRepeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
        -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
    $principal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$env:USERNAME" `
        -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger @($triggerLogon, $triggerRepeat) `
        -Principal $principal -Settings $settings -Force | Out-Null
    Log "boot task $name registered (AtLogOn + 5min, user $env:USERNAME)"
}

function Invoke-Apply {
    Require-Admin
    $mode = Get-WslMode
    if ($mode -eq "mirrored") { Log "already mirrored; nothing to do"; return 0 }
    Assert-Idle

    $backupDir = Join-Path $env:ProgramData "lab\backup"
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
    $backup = Join-Path $backupDir "wslconfig-$stamp.bak"
    if (Test-Path -LiteralPath $configPath) { Copy-Item -LiteralPath $configPath -Destination $backup -Force }
    Save-State @{
        stamp = $stamp
        mode_before = $mode
        backup = $(if (Test-Path -LiteralPath $backup) { $backup } else { "" })
        portproxy_before = Get-PortProxyText
        portproxy_task = $portProxyTask
        executor_task = $executorTask
        tailscale_before = Get-TailscaleBackend
    }

    try {
        Log "stopping $executorTask"
        Stop-ScheduledTask -TaskName $executorTask -ErrorAction SilentlyContinue
        Log "stopping/disabling $portProxyTask"
        Stop-ScheduledTask -TaskName $portProxyTask -ErrorAction SilentlyContinue
        Disable-ScheduledTask -TaskName $portProxyTask -ErrorAction SilentlyContinue | Out-Null
        Log "removing 2222 portproxy"
        Invoke-Native { & netsh.exe interface portproxy delete v4tov4 listenport=2222 listenaddress=0.0.0.0 2>$null } | Out-Null

        Log "writing .wslconfig (networkingMode=mirrored)"
        Write-Config (Set-MirroredConfig (Get-ConfigText))
        Log (Get-ConfigText)

        Log "wsl --shutdown"
        Invoke-Native { & wsl.exe --shutdown } | Out-Null
        if (-not (Wait-WslStopped 30)) { throw "WSL 未在 30s 内停止" }

        Log "starting WSL"
        Invoke-Native { & wsl.exe -e true 2>$null } | Out-Null
        if (-not (Wait-Labd 90)) { throw "labd 未在 90s 内变为 active" }

        $newMode = Get-WslMode
        Log "new mode = $newMode"
        if ($newMode -ne "mirrored") { throw "mode 仍为 $newMode" }

        $execState = Clean-WslOutput (Invoke-Native { & wsl.exe -e bash -lc 'systemctl is-active labd-exec-tcp' 2>$null })
        Log "labd-exec-tcp = $execState"
        if ($execState -ne "active") { throw "labd-exec-tcp 不是 active" }

        if (-not (Test-WslLoopback $ProbePort)) { throw "WSL 回连 Windows loopback 失败" }
        if (-not (Test-Tcp "127.0.0.1" 2222 5000)) { Log "WARN: 127.0.0.1:2222 不可达" }
        $portHost = Test-MemberPort
        if ($portHost) {
            Log "2222 reachable via LAN $portHost (Windows self-test)"
        } else {
            Log "WARN: Windows 自测 LAN 2222 失败；hairpin 可能不可靠，请从外部机器复核 ssh -p 2222"
        }

        $tail = Get-TailscaleBackend
        Log "tailscale = $tail"
        if ($tail -ne "Running" -and $tail -ne "unknown") { throw "Tailscale backend=$tail" }
        if ($tail -eq "unknown") { Log "WARN: 无法解析 Tailscale 状态，切换后请人工复核" }

        $status = Get-LabdStatus
        Log "labd = queue=$($status.queue) running=$($status.running)"
        if (-not $status) { throw "mirrored 后读不到 labd 状态" }

        Install-BootTask
        Start-Executor
        Log "PASS: mirrored active; portproxy task stays disabled (WSL sshd binds 2222 directly)"
        return 0
    } catch {
        Log "ERROR: $($_.Exception.Message)"
        Rollback-Internal $_.Exception.Message
        return 1
    }
}

function Invoke-Rollback {
    Require-Admin
    Rollback-Internal "manual rollback"
    return 0
}

switch ($Action) {
    "Check" {
        Log "action=Check"
        Show-Current
        $status = Get-LabdStatus
        if ($status) {
            if (($status.queue -eq 0) -and ($status.running -eq 0)) { Log "idle=yes" } else { Log "idle=no" }
        }
        exit 0
    }
    "Apply" {
        Log "action=Apply (log=$log)"
        Show-Current
        exit (Invoke-Apply)
    }
    "Rollback" {
        Log "action=Rollback (log=$log)"
        exit (Invoke-Rollback)
    }
    "BootTask" {
        Log "action=BootTask"
        Require-Admin
        Install-BootTask
        exit 0
    }
}

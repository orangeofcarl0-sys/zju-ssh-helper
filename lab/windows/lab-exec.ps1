# lab-exec.ps1 — Windows executor for labd (SSH tunnel + TCP)
#
# Runs as the non-admin local user `labrunner` via the LAB-Executor task.
#
# Transport:
#   ssh.exe -N -L 127.0.0.1:<free port>:/run/labd-exec/exec.sock labexec@<wsl>:2222
#   local TcpClient -> that port -> WSL labd-exec-tcp -> labd Unix socket
#
# The local port is chosen per connection (LocalPort=0); 17867/17869 appear only
# in old comments and are NOT the runtime value.
#
# Why not stdio over ssh?  Windows OpenSSH 9.5p2 does not forward redirected
# stdin until EOF, which breaks bidirectional JSON-RPC.  The TCP tunnel is
# reliable and still authenticated by the labexec SSH key.
param(
    [switch]$Once,
    [switch]$SelfTest,
    [switch]$CleanupSnapshots,
    [string]$SshExe = "$env:WINDIR\System32\OpenSSH\ssh.exe",
    [string]$LabHome = "C:\ProgramData\lab",
    [string]$HostName = "127.0.0.1",
    [int]$Port = 2222,
    [int]$LocalPort = 0,   # 0 = pick a free local port per connection
    [string]$User = "labexec",
    [string]$WorkerId = "$env:COMPUTERNAME-labrunner"
)

$ErrorActionPreference = "Continue"

function Write-Crash([string]$Message) {
    try {
        $path = Join-Path $LabHome "logs\lab-exec-crash.log"
        [IO.File]::AppendAllText($path,
            ("[{0}] [pid {1}] {2}`r`n" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $PID, $Message),
            [Text.Encoding]::UTF8)
    } catch { }
}

$SnapshotMaxBytes = 5GB
$SnapshotMinFreeBytes = 10GB
$SnapshotRetentionDays = 14
$SnapshotMaxTotalBytes = 20GB
# Optional runtime config written by install-labexec.ps1.  Without it every value
# below is a hardcoded constant, which made -LabHome / -WslPort impossible to honor.
# Must run after Write-Crash exists (the catch uses it).
$script:ConfigPath = Join-Path $PSScriptRoot "lab-exec.json"
if (Test-Path -LiteralPath $script:ConfigPath) {
    try {
        $cfg = Get-Content -LiteralPath $script:ConfigPath -Raw | ConvertFrom-Json
        if ($cfg.lab_home) { $LabHome = [string]$cfg.lab_home }
        if ($cfg.wsl_host) { $HostName = [string]$cfg.wsl_host }
        if ($cfg.wsl_port) { $Port = [int]$cfg.wsl_port }
        if ($cfg.ssh_user) { $User = [string]$cfg.ssh_user }
        if ($cfg.ssh_exe) { $SshExe = [string]$cfg.ssh_exe }
        if ($cfg.worker_id) { $WorkerId = [string]$cfg.worker_id }
        if ($cfg.snapshot_max_bytes) { $SnapshotMaxBytes = [int64]$cfg.snapshot_max_bytes }
        if ($cfg.snapshot_min_free_bytes) { $SnapshotMinFreeBytes = [int64]$cfg.snapshot_min_free_bytes }
        if ($null -ne $cfg.snapshot_retention_days) { $SnapshotRetentionDays = [int]$cfg.snapshot_retention_days }
        if ($null -ne $cfg.snapshot_max_total_bytes) { $SnapshotMaxTotalBytes = [int64]$cfg.snapshot_max_total_bytes }
    } catch {
        # A malformed config must not take the executor down silently: the
        # defaults above still work, and this line lands in the crash log.
        Write-Crash ("lab-exec.json parse failed: " + $_.Exception.Message)
    }
}

trap {
    $msg = "TRAP: " + $_.Exception.GetType().FullName + ": " + $_.Exception.Message +
           " @ " + $_.InvocationInfo.PositionMessage
    Write-Crash $msg
    break
}

$script:tunnel = $null
$script:client = $null
$script:reader = $null
$script:writer = $null
$script:connected = $false
$script:nextId = 0
$script:outQueue = New-Object System.Collections.Concurrent.ConcurrentQueue[string]
$script:currentJob = $null
$script:currentProcess = $null
$script:currentJobHandle = [IntPtr]::Zero
$script:pendingFinish = $null
# Output that could not be sent because the link died mid-job.  Kept until the
# next successful Connect and sent *before* pendingFinish, otherwise labd sees a
# finished job with an empty log (observed in the restart drill).
$script:pendingOutput = $null
# Bumped by labd on every hello; sent with executor.next so a half-dead older
# connection can't steal a job and write it to its closed socket.
$script:Session = 0

$keyPath = Join-Path $LabHome "ssh\labexec_ed25519"
$knownHosts = Join-Path $LabHome "ssh\known_hosts"
$logDir = Join-Path $LabHome "logs"
$logFile = Join-Path $logDir "lab-exec.log"

function Write-Log([string]$Message) {
    $line = "[{0}] [pid {1}] {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $PID, $Message
    try {
        if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
        Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
    } catch { }
}

function Get-FreePort {
    $listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port
    $listener.Stop()
    return $port
}

function Start-Tunnel {
    if (-not (Test-Path $SshExe)) { throw "找不到 ssh.exe: $SshExe" }
    if (-not (Test-Path $keyPath)) { throw "找不到执行器密钥: $keyPath" }
    if (-not (Test-Path $knownHosts)) { throw "找不到 known_hosts: $knownHosts" }

    # SSH streamlocal forward: local 127.0.0.1:17867 -> WSL Unix socket.
    # Do NOT use 127.0.0.1:17867 on the WSL side: wslrelay would expose it
    # to Windows without the SSH key and steal the local bind.
    $forward = "127.0.0.1:{0}:/run/labd-exec/exec.sock" -f $LocalPort
    $args = @(
        '-N', '-T',
        '-L', $forward,
        '-p', "$Port",
        '-i', $keyPath,
        '-o', 'IdentitiesOnly=yes',
        '-o', 'StrictHostKeyChecking=yes',
        '-o', "UserKnownHostsFile=$knownHosts",
        '-o', 'ConnectTimeout=10',
        '-o', 'ServerAliveInterval=15',
        '-o', 'ServerAliveCountMax=3',
        '-o', 'ExitOnForwardFailure=yes',
        "$User@$HostName"
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $SshExe
    $psi.Arguments = ($args | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }) -join ' '
    $psi.UseShellExecute = $false
    $psi.RedirectStandardError = $true
    $psi.RedirectStandardOutput = $false
    $psi.CreateNoWindow = $true
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $p = [System.Diagnostics.Process]::Start($psi)
    $p.add_ErrorDataReceived({ param($s, $e) if ($null -ne $e.Data) { Write-Log ("ssh: " + $e.Data) } })
    $p.BeginErrorReadLine()
    return $p
}

function Open-Rpc {
    $deadline = (Get-Date).AddSeconds(15)
    while ($true) {
        if ($script:tunnel -and $script:tunnel.HasExited) {
            throw ("tunnel exited: " + $script:tunnel.ExitCode)
        }
        try {
            $c = New-Object System.Net.Sockets.TcpClient
            $c.Connect("127.0.0.1", $LocalPort)
            $stream = $c.GetStream()
            $stream.ReadTimeout = 45000
            $script:client = $c
            $script:reader = New-Object System.IO.StreamReader($stream, (New-Object System.Text.UTF8Encoding($false)), $false)
            $script:writer = New-Object System.IO.StreamWriter($stream, (New-Object System.Text.UTF8Encoding($false)))
            $script:writer.AutoFlush = $true
            $script:connected = $true
            return
        } catch {
            if ((Get-Date) -gt $deadline) { throw ("无法连接本地隧道 127.0.0.1:{0}: {1}" -f $LocalPort, $_.Exception.Message) }
            Start-Sleep -Milliseconds 300
        }
    }
}

function Close-Rpc {
    $script:connected = $false
    try { if ($script:reader) { $script:reader.Close() } } catch { }
    try { if ($script:writer) { $script:writer.Close() } } catch { }
    try { if ($script:client) { $script:client.Close() } } catch { }
    $script:reader = $null
    $script:writer = $null
    $script:client = $null
}

function Invoke-Rpc([string]$Method, [hashtable]$Params) {
    if (-not $script:connected) { throw "not connected" }
    $script:nextId++
    $req = @{ jsonrpc = '2.0'; id = $script:nextId; method = $Method; params = $Params } |
        ConvertTo-Json -Compress -Depth 12
    $script:writer.WriteLine($req)
    # Application-level timeout: a dead streamlocal/TCP half-close does not
    # always surface as EOF, so never block forever on ReadLine().
    $readTask = $script:reader.ReadLineAsync()
    if (-not $readTask.Wait(45000)) { throw ("rpc timeout: " + $Method) }
    $line = $readTask.Result
    if ($null -eq $line) { throw "connection closed" }
    $resp = $line | ConvertFrom-Json
    if ($resp.error) { throw ("{0}: {1}" -f $resp.error.code, $resp.error.message) }
    return $resp.result
}

function Send-Event([string]$Method, [hashtable]$Params) {
    try {
        return (Invoke-Rpc $Method $Params)
    } catch {
        Write-Log ("rpc failed: " + $_.Exception.Message)
        $script:connected = $false
        return $null
    }
}

function Send-OutputChunks([string]$JobId, [string]$Text) {
    # labd 的 JSON-RPC 读取有 1 MB 单行上限（server.py），整份输出一次发会被直接
    # 断开连接并静默丢掉全部日志。按 256 KB 分块；超过 32 MB 只发头尾，避免
    # executor 把 GB 级输出全留在内存里。
    $maxTotal = 32 * 1024 * 1024
    if ($Text.Length -gt $maxTotal) {
        $head = $Text.Substring(0, 1MB)
        $tail = $Text.Substring($Text.Length - 1MB)
        $Text = $head + "`r`n[output truncated at 32MB]`r`n" + $tail
    }
    $chunkSize = 256 * 1024
    for ($i = 0; $i -lt $Text.Length; $i += $chunkSize) {
        $n = [Math]::Min($chunkSize, $Text.Length - $i)
        $res = Send-Event 'executor.output' @{
            worker_id = $WorkerId
            job_id = $JobId
            chunk = $Text.Substring($i, $n)
        }
        if ($null -eq $res) { return 'retry' }     # 连接断了：保留，重连后补发
        if ($res.ok -eq $false) {                  # 日志到顶 / 非本 worker：永久失败
            Write-Log ("output rejected: " + $res.error)
            return 'drop'
        }
    }
    return 'sent'
}

function Connect {
    # A fixed local port can be stuck in TIME_WAIT or held by an orphan
    # tunnel from an earlier executor instance.  Use a fresh port each time.
    if (-not $LocalPort -or $LocalPort -eq 0) { $LocalPort = Get-FreePort }
    Write-Log ("using local port " + $LocalPort)
    $script:tunnel = Start-Tunnel
    Open-Rpc
    $hello = Invoke-Rpc 'executor.hello' @{
        worker_id = $WorkerId
        host = $env:COMPUTERNAME
        capacity = @{ cpu_slots = 28; gpu_slots = 1; max_jobs = 1 }
        version = "0.1.0"
    }
    Write-Log ("connected: worker=" + $WorkerId + " log_dir=" + $hello.log_dir)
    if ($null -ne $hello.session) { $script:Session = [int]$hello.session }
    if ($script:pendingOutput) {
        $po = $script:pendingOutput
        $r = Send-OutputChunks $po.job_id $po.chunk
        if ($r -eq 'retry') {
            # Still disconnected: keep both the output and the finish for the next
            # reconnect.  Sending finish first would mark the job done with no log.
            return
        }
        $script:pendingOutput = $null
        Write-Log ("sent deferred output for " + $po.job_id + " (" + $po.chunk.Length + " chars)")
    }
    if ($script:pendingFinish) {
        Send-Event 'executor.finished' $script:pendingFinish | Out-Null
        $script:pendingFinish = $null
    }
    if ($script:currentJob -and $script:currentProcess -and (-not $script:currentProcess.HasExited)) {
        Send-Event 'executor.reconcile' @{
            worker_id = $WorkerId
            jobs = @(@{ job_id = $script:currentJob.id; pid = $script:currentProcess.Id })
        } | Out-Null
    }
}

function Read-NewText([string]$Path, [ref]$Pos) {
    if (-not (Test-Path -LiteralPath $Path)) { return "" }
    try {
        $fs = [System.IO.File]::Open($Path, [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        try {
            if ($fs.Length -le $Pos.Value) { return "" }
            $fs.Position = $Pos.Value
            $len = [int]($fs.Length - $Pos.Value)
            $buf = New-Object byte[] $len
            $read = $fs.Read($buf, 0, $len)
            $Pos.Value = $Pos.Value + $read
            return [System.Text.Encoding]::UTF8.GetString($buf, 0, $read)
        } finally { $fs.Close() }
    } catch { return "" }
}

function Drain-Output {
    if ($null -eq $script:currentJob) { return }
    $text = Read-NewText $script:outFile ([ref]$script:outPos)
    $errText = Read-NewText $script:errFile ([ref]$script:errPos)
    if ($errText) { $text += "[stderr] " + $errText }
    if ($text.Length -gt 0) {
        Send-Event 'executor.output' @{
            job_id = $script:currentJob.id
            chunk = $text
        } | Out-Null
    }
}

function Stop-JobObject([string]$Reason) {
    if ($script:currentJobHandle -ne [IntPtr]::Zero) {
        try { [LabExec.Native]::TerminateJobObject($script:currentJobHandle, 1) | Out-Null } catch { }
    }
    Write-Log ("terminated job " + $script:currentJob.id + ": " + $Reason)
}

function Join-Args($argList) {
    $parts = @()
    foreach ($a in @($argList)) {
        $s = [string]$a
        if ($s -eq "") { $parts += '""' }
        elseif ($s -match '[ \t"]') {
            $escaped = $s -replace '\\', '\\\\' -replace '"', '\"'
            $parts += ('"' + $escaped + '"')
        } else { $parts += $s }
    }
    return ($parts -join ' ')
}

function Get-PathBytes([string]$Path) {
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        return [int64](Get-Item -LiteralPath $Path).Length
    }
    $sum = (Get-ChildItem -LiteralPath $Path -Recurse -Force -File -ErrorAction SilentlyContinue |
        Measure-Object -Property Length -Sum).Sum
    if ($null -eq $sum) { return [int64]0 }
    return [int64]$sum
}

function Test-WinExecSafety($argv) {
    $exe = [string]$argv[0]
    if (-not [System.IO.Path]::IsPathRooted($exe)) {
        throw "win_exec argv[0] must be an absolute path"
    }
    $deny = @(
        "cmd.exe", "powershell.exe", "pwsh.exe", "wscript.exe", "cscript.exe",
        "mshta.exe", "rundll32.exe", "regsvr32.exe", "certutil.exe", "bitsadmin.exe"
    )
    $name = [System.IO.Path]::GetFileName($exe).ToLowerInvariant()
    if ($deny -contains $name) {
        throw "win_exec denied executable: $name"
    }
}

function Remove-OldSnapshots([string]$KeepJobId = "") {
    $root = Join-Path $LabHome "snapshots"
    if (-not (Test-Path -LiteralPath $root)) { return }
    $cutoff = (Get-Date).AddDays(-1 * [Math]::Max(0, $SnapshotRetentionDays))
    $items = @()
    foreach ($dir in @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue)) {
        if ($KeepJobId -and $dir.Name -eq $KeepJobId) { continue }
        $created = $dir.LastWriteTime
        $bytes = [int64]0
        $manifestPath = Join-Path $dir.FullName "manifest.json"
        if (Test-Path -LiteralPath $manifestPath) {
            try {
                $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
                if ($manifest.created) { $created = [datetime]$manifest.created }
                foreach ($entry in @($manifest.paths)) {
                    if ($entry.bytes) { $bytes += [int64]$entry.bytes }
                }
            } catch { }
        }
        try {
            if ($bytes -le 0) { $bytes = [int64](Get-PathBytes $dir.FullName) }
            $items += [pscustomobject]@{
                Dir = $dir.FullName
                Name = $dir.Name
                Created = $created
                Bytes = $bytes
            }
        } catch {
            Write-Log ("snapshot cleanup skip " + $dir.Name + ": " + $_.Exception.Message)
        }
    }
    $removed = 0
    $removedBytes = [int64]0
    if ($SnapshotRetentionDays -gt 0) {
        foreach ($item in @($items | Where-Object { $_.Created -lt $cutoff } | Sort-Object Created)) {
            Remove-Item -LiteralPath $item.Dir -Recurse -Force -ErrorAction SilentlyContinue
            if (-not (Test-Path -LiteralPath $item.Dir)) {
                $removed++
                $removedBytes += $item.Bytes
                $items = @($items | Where-Object { $_.Dir -ne $item.Dir })
            }
        }
    }
    if ($SnapshotMaxTotalBytes -gt 0) {
        $total = [int64](($items | Measure-Object -Property Bytes -Sum).Sum)
        if ($null -eq $total) { $total = [int64]0 }
        foreach ($item in @($items | Sort-Object Created)) {
            if ($total -le $SnapshotMaxTotalBytes) { break }
            Remove-Item -LiteralPath $item.Dir -Recurse -Force -ErrorAction SilentlyContinue
            if (-not (Test-Path -LiteralPath $item.Dir)) {
                $total -= $item.Bytes
                $removed++
                $removedBytes += $item.Bytes
            }
        }
    }
    if ($removed -gt 0) {
        Write-Log ("snapshot cleanup removed " + $removed + " dirs, " + $removedBytes + " bytes")
    }
}

function New-JobSnapshot($job) {
    Remove-OldSnapshots ([string]$job.id)
    $paths = @($job.snapshot.paths)
    if ($paths.Count -eq 0) { return $null }
    $max = if ($job.snapshot.max_bytes) { [int64]$job.snapshot.max_bytes } else { $SnapshotMaxBytes }
    $root = Join-Path (Join-Path $LabHome "snapshots") ([string]$job.id)
    $total = [int64]0
    foreach ($p in $paths) {
        if (Test-Path -LiteralPath ([string]$p)) { $total += Get-PathBytes ([string]$p) }
    }
    $driveRoot = [System.IO.Path]::GetPathRoot($LabHome)
    $drive = New-Object System.IO.DriveInfo($driveRoot)
    if ($drive.AvailableFreeSpace -lt ($total + $SnapshotMinFreeBytes)) {
        throw "snapshot refused: free space below reserve (need $total + $SnapshotMinFreeBytes bytes)"
    }
    if ($max -gt 0 -and $total -gt $max) {
        throw "snapshot refused: $total bytes exceeds limit $max"
    }
    New-Item -ItemType Directory -Force -Path $root | Out-Null
    $entries = @()
    $index = 0
    try {
        foreach ($p in $paths) {
            $index++
            $source = [string]$p
            if (-not (Test-Path -LiteralPath $source)) {
                $entries += @{ source = $source; target = $null; exists = $false; bytes = 0 }
                continue
            }
            $dest = Join-Path $root ("path$index")
            Copy-Item -LiteralPath $source -Destination $dest -Recurse -Force
            $entries += @{ source = $source; target = $dest; exists = $true; bytes = (Get-PathBytes $source) }
        }
    } catch {
        Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
        throw
    }
    $manifest = [ordered]@{
        job_id = [string]$job.id
        cwd = [string]$job.cwd
        created = (Get-Date).ToString("o")
        auto_rollback = [bool]$job.snapshot.auto_rollback
        paths = $entries
    }
    $manifest | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $root "manifest.json") -Encoding UTF8
    return [pscustomobject]@{
        dir = $root
        auto_rollback = [bool]$job.snapshot.auto_rollback
        paths = $entries
    }
}

function Restore-JobSnapshot($snapshot) {
    foreach ($entry in @($snapshot.paths)) {
        if (-not $entry.exists) { continue }
        $target = [string]$entry.source
        $source = [string]$entry.target
        if (-not $source -or -not (Test-Path -LiteralPath $source)) { continue }
        if (Test-Path -LiteralPath $target) {
            Remove-Item -LiteralPath $target -Recurse -Force
        }
        Copy-Item -LiteralPath $source -Destination $target -Recurse -Force
    }
}

function Run-Job($job) {
    Write-Log ("run-job start id=" + $job.id)
    $script:currentJob = $job
    $argv = @($job.argv)
    if ($argv.Count -lt 1) {
        Send-Event 'executor.finished' @{
            worker_id = $WorkerId; job_id = $job.id; state = 'failed'; exit_code = 1
            error = 'empty argv'
        } | Out-Null
        $script:currentJob = $null
        return
    }

    $memMb = 0
    if ($job.resources -and $job.resources.mem_mb) { $memMb = [int]$job.resources.mem_mb }
    $jobDir = Join-Path (Join-Path $LabHome "jobs") $job.id
    $argLine = ""
    if ($argv.Count -gt 1) { $argLine = Join-Args ($argv[1..($argv.Count - 1)]) }
    Write-Log ("argLine=" + $argLine)

    $proc = $null
    $snapshot = $null
    $outTask = $null
    $errTask = $null
    $script:currentJobHandle = [IntPtr]::Zero
    $state = 'failed'
    $errorText = ''
    try {
        # Keep CreateJob inside the try: if it throws, the executor must
        # report a failure and stay alive, not exit silently.
        Write-Log ("create job object mem=" + $memMb)
        $script:currentJobHandle = [LabExec.Native]::CreateJob($memMb, 64)
        Write-Log "job object created"
        Write-Log ("mkdir " + $jobDir)
        New-Item -ItemType Directory -Force -Path $jobDir | Out-Null
        Write-Log "job dir ready"

        if ($job.kind -eq 'win_exec') { Test-WinExecSafety $argv }
        if ($job.snapshot -and @($job.snapshot.paths).Count -gt 0) {
            $snapshot = New-JobSnapshot $job
            if ($snapshot) { Write-Log ("snapshot " + $snapshot.dir) }
        }

        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = [string]$argv[0]
        if ($argLine) { $psi.Arguments = $argLine }
        $psi.WorkingDirectory = [string]$job.cwd
        $psi.UseShellExecute = $false
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.CreateNoWindow = $true
        $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
        $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
        if ($job.env) {
            foreach ($k in $job.env.PSObject.Properties.Name) {
                $psi.EnvironmentVariables[$k] = [string]$job.env.$k
            }
        }
        $psi.EnvironmentVariables['LAB_JOB_ID'] = [string]$job.id
        $psi.EnvironmentVariables['LAB_USER'] = [string]$job.uid

        # Process.Start (not Start-Process): under a batch logon there is no
        # interactive desktop, and Start-Process can block indefinitely.
        Write-Log ("Process.Start " + $argv[0])
        $proc = [System.Diagnostics.Process]::Start($psi)
        Write-Log ("process started pid=" + $proc.Id)
        $script:currentProcess = $proc
        $outTask = $proc.StandardOutput.ReadToEndAsync()
        $errTask = $proc.StandardError.ReadToEndAsync()
        Write-Log ("proc started pid=" + $proc.Id + " hasExited=" + $proc.HasExited)
        $assigned = [LabExec.Native]::AssignProcessToJobObject($script:currentJobHandle, $proc.Handle)
        $winerr = [System.Runtime.InteropServices.Marshal]::GetLastWin32Error()
        Write-Log ("job object assign=" + $assigned + " winerr=" + $winerr)

        Send-Event 'executor.started' @{ worker_id = $WorkerId; job_id = $job.id; pid = $proc.Id } | Out-Null
        Write-Log ("job " + $job.id + " started pid=" + $proc.Id + " mem=" + $memMb + "MB")

        $started = Get-Date
        $lastBeat = Get-Date
        $timeoutSec = 0
        if ($job.timeout_sec) { $timeoutSec = [int]$job.timeout_sec }

        while (-not $proc.HasExited) {
            if ($timeoutSec -gt 0 -and ((Get-Date) - $started).TotalSeconds -gt $timeoutSec) {
                Stop-JobObject "timeout ${timeoutSec}s"
                $state = 'timeout'
                $errorText = "timeout ${timeoutSec}s"
                break
            }
            if (((Get-Date) - $lastBeat).TotalSeconds -ge 5) {
                Write-Log ("heartbeat job=" + $job.id + " exited=" + $proc.HasExited)
                $hb = Send-Event 'executor.heartbeat' @{
                    worker_id = $WorkerId
                    job_id = $job.id
                    pid = $proc.Id
                    cpu_slots_free = 28
                    gpu_free = $true
                }
                if ($hb -and $hb.cancel) {
                    Stop-JobObject "canceled by labd"
                    $state = 'canceled'
                    $errorText = 'canceled'
                    break
                }
                $lastBeat = Get-Date
            }
            Start-Sleep -Milliseconds 200
        }

        Write-Log ("loop done state=" + $state + " exited=" + $proc.HasExited)
        if ($state -ne 'timeout' -and $state -ne 'canceled') {
            # Do NOT call WaitForExit() without a timeout: on PowerShell 5.1
            # it can block forever waiting for async output handlers, even
            # though the process has already exited.
            Start-Sleep -Milliseconds 300
            $state = if ($proc.ExitCode -eq 0) { 'done' } else { 'failed' }
            $errorText = ""
        }
    } catch {
        $state = 'failed'
        $errorText = $_.Exception.Message
        Write-Log ("job " + $job.id + " failed to start: " + $errorText)
    } finally {
        $outText = ""
        $errText = ""
        if ($outTask) { try { $outText = $outTask.Result } catch { } }
        if ($errTask) { try { $errText = $errTask.Result } catch { } }
        $chunk = $outText
        if ($errText) { $chunk += "[stderr] " + $errText }
        if ($chunk.Length -gt 0) {
            $r = Send-OutputChunks $job.id $chunk
            if ($r -eq 'retry') {
                # Link died mid-job: keep the text and replay it right after the next
                # hello (before pendingFinish), otherwise the job finishes with no log.
                $script:pendingOutput = @{ job_id = $job.id; chunk = $chunk }
                Write-Log ("output deferred (" + $chunk.Length + " chars)")
            }
        }
        try { [IO.File]::WriteAllText((Join-Path $jobDir "stdout.log"), $outText, [Text.Encoding]::UTF8) } catch { }
        try { [IO.File]::WriteAllText((Join-Path $jobDir "stderr.log"), $errText, [Text.Encoding]::UTF8) } catch { }
        Write-Log ("finally: collected output, sending finish state=" + $state)
        $exitCode = $null
        $peakMb = $null
        if ($proc) {
            try { $exitCode = $proc.ExitCode } catch { }
            try { $peakMb = [int]($proc.PeakWorkingSet64 / 1MB) } catch { }
        }
        if ($snapshot -and $snapshot.auto_rollback -and ($state -eq 'failed' -or $state -eq 'timeout')) {
            try {
                Restore-JobSnapshot $snapshot
                Write-Log ("snapshot restored " + $snapshot.dir)
            } catch {
                $errorText = ($errorText + " | rollback failed: " + $_.Exception.Message).Trim()
                Write-Log ("snapshot restore failed: " + $_.Exception.Message)
            }
        }
        $finish = @{
            worker_id = $WorkerId
            job_id = $job.id
            state = $state
            exit_code = $exitCode
            error = $errorText
            peak_rss_mb = $peakMb
        }
        if (-not (Send-Event 'executor.finished' $finish)) {
            $script:pendingFinish = $finish
        }
        Write-Log ("job " + $job.id + " finished state=" + $state + " exit=" + $exitCode)
        if ($script:currentJobHandle -ne [IntPtr]::Zero) {
            try { [LabExec.Native]::CloseHandle($script:currentJobHandle) | Out-Null } catch { }
        }
        $script:currentJobHandle = [IntPtr]::Zero
        $script:currentProcess = $null
        $script:currentJob = $null
    }
}

function SelfTest {
    Write-Log "self-test start"
    $ok = $true
    if (-not (Test-Path $SshExe)) { Write-Log "FAIL ssh.exe"; $ok = $false }
    if (-not (Test-Path $keyPath)) { Write-Log "FAIL key"; $ok = $false }
    if (-not (Test-Path $knownHosts)) { Write-Log "FAIL known_hosts"; $ok = $false }
    try {
        $v = & $SshExe -V 2>&1 | Out-String
        Write-Log ("ssh: " + $v.Trim())
    } catch {
        Write-Log ("FAIL ssh -V: " + $_.Exception.Message); $ok = $false
    }
    if ($ok) {
        try {
            if (-not $LocalPort -or $LocalPort -eq 0) { $LocalPort = Get-FreePort }
            $script:tunnel = Start-Tunnel
            Open-Rpc
            $h = Invoke-Rpc 'hello' @{}
            Write-Log ("hello: uid=" + $h.uid + " role=" + $h.user.role)
            Close-Rpc
            try { $script:tunnel.Kill() } catch { }
        } catch {
            Write-Log ("FAIL tunnel/rpc: " + $_.Exception.Message)
            $ok = $false
        }
    }
    if ($ok) { Write-Log "self-test OK" }
    return $ok
}

if ($CleanupSnapshots) {
    Write-Host ("cleanup root=" + $LabHome + " days=" + $SnapshotRetentionDays + " max=" + $SnapshotMaxTotalBytes)
    Remove-OldSnapshots ""
    Write-Host "cleanup done"
    exit 0
}

# ---- main ----
# 单实例锁：launcher 现在是"父进程 + 子进程执行器"，launcher 被外部杀掉时孤儿执行器
# 会继续服务；5 分钟触发器会把 launcher 拉起来，不能再起第二个执行器。
# 文件句柄随进程退出自动释放（被强杀也会释放），所以不需要清理陈旧锁。
$script:LockPath = Join-Path $LabHome "logs\executor.lock"
try {
    New-Item -ItemType Directory -Force -Path (Join-Path $LabHome "logs") | Out-Null
    $script:LockStream = [IO.File]::Open($script:LockPath, 'OpenOrCreate', 'ReadWrite', 'None')
} catch {
    Write-Crash "another executor already holds $script:LockPath; exiting this instance"
    exit 0
}
Write-Crash "main: start"
# Decisive probe: this fires if the PowerShell engine exits on its own (including
# `exit`).  If the process dies WITHOUT this line, it was terminated externally.
Register-EngineEvent -SourceIdentifier PowerShell.Exiting -Action {
    try {
        $p = 'C:\ProgramData\lab\logs\lab-exec-crash.log'
        [IO.File]::AppendAllText($p,
            ("[{0}] [pid {1}] ENGINE EXITING LASTEXITCODE={2}`r`n" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $PID, $LASTEXITCODE),
            [Text.Encoding]::UTF8)
    } catch { }
} | Out-Null
Add-Type -Path (Join-Path $PSScriptRoot "LabExecNative.cs")
Write-Crash "main: add-type done"

if ($SelfTest) {
    if (SelfTest) { exit 0 } else { exit 1 }
}

try { Remove-OldSnapshots "" } catch { Write-Log ("snapshot cleanup failed: " + $_.Exception.Message) }

$backoff = 1
while ($true) {
    try {
        Write-Crash "main: connecting"
        Connect
        Write-Crash "main: connected"
        $backoff = 1
        if ($Once) {
            $np = @{ worker_id = $WorkerId; timeout_sec = 10 }
            if ($script:Session -gt 0) { $np.session = $script:Session }
            $r = Invoke-Rpc 'executor.next' $np
            if ($r.job) { Run-Job $r.job }
            Write-Log ("once: job=" + ($r.job | ConvertTo-Json -Compress -Depth 6))
            Close-Rpc
            if ($script:tunnel) { try { $script:tunnel.Kill() } catch { } }
            break
        }
        while ($true) {
            Write-Crash "main: next request"
            $np = @{ worker_id = $WorkerId; timeout_sec = 30 }
            if ($script:Session -gt 0) { $np.session = $script:Session }
            $r = Invoke-Rpc 'executor.next' $np
            Write-Crash ("main: next returned job=" + [bool]$r.job)
            if ($r.job) { Run-Job $r.job }
        }
    } catch {
        Write-Crash ("CATCH: " + $_.Exception.GetType().FullName + ": " + $_.Exception.Message)
        Write-Log ("connection error: " + $_.Exception.Message)
        Close-Rpc
        if ($script:tunnel) { try { $script:tunnel.Kill() } catch { } }
        $script:tunnel = $null
        Start-Sleep -Seconds $backoff
        $backoff = [Math]::Min(30, $backoff * 2)
    }
}

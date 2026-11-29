# lab-exec-launcher.ps1 — keep the executor alive, as a separate child process.
#
# Why a child process (changed 2026-11-30):
#   The old launcher ran `& lab-exec.ps1` in its own process.  When the launcher
#   process was killed externally (observed twice, Task Scheduler returned
#   ERROR_FILE_NOT_FOUND), the executor died with it and the job it was serving
#   was lost.  With a child process, a launcher kill leaves the executor running;
#   the single-instance lock in lab-exec.ps1 prevents the 5-minute trigger from
#   starting a second executor.
#
# Log: <lab_home>\logs\lab-exec-launcher.log  (pid + timestamp on every line)
$ErrorActionPreference = "Continue"

$labHome = "C:\ProgramData\lab"
$cfgPath = Join-Path $PSScriptRoot "lab-exec.json"
if (Test-Path -LiteralPath $cfgPath) {
    try {
        $cfg = Get-Content -LiteralPath $cfgPath -Raw | ConvertFrom-Json
        if ($cfg.lab_home) { $labHome = [string]$cfg.lab_home }
    } catch { }
}
$logDir = Join-Path $labHome "logs"
$log = Join-Path $logDir "lab-exec-launcher.log"
$executor = Join-Path $labHome "lab-exec.ps1"
$lockPath = Join-Path $logDir "executor.lock"
# Full path: the task runs as labrunner via a batch logon, PATH may be minimal.
$psExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"

function Log([string]$m) {
    try {
        New-Item -ItemType Directory -Force -Path $logDir | Out-Null
        Add-Content -LiteralPath $log -Value ("[{0}] [pid {1}] {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $PID, $m) -Encoding UTF8
    } catch { }
}

# The lock is held by a live executor for its whole lifetime.
function Test-ExecutorAlive {
    try {
        $fs = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
        $fs.Close()
        return $false
    } catch {
        return $true
    }
}

Log ("launcher start (ps=" + $psExe + ")")
while ($true) {
    if (Test-ExecutorAlive) {
        Log "executor already running (orphan from an earlier launcher); supervising"
        Start-Sleep -Seconds 30
        continue
    }
    $started = Get-Date
    try {
        $childArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + $executor + '"'
        $p = Start-Process -FilePath $psExe -ArgumentList $childArgs -PassThru -WindowStyle Hidden
        $null = $p.Handle   # keep the handle so ExitCode stays readable
        while (-not $p.HasExited) {
            Start-Sleep -Seconds 10
            Log ("executor alive pid=" + $p.Id)
        }
        $code = "?"
        try { $code = $p.ExitCode } catch { }
        $ran = [int]((Get-Date) - $started).TotalSeconds
        Log ("executor exited pid=" + $p.Id + " code=" + $code + " after=" + $ran + "s")
        # A very short run usually means "lock already held" (another instance is
        # serving) or a broken install; back off longer instead of spinning.
        if ($ran -lt 15) { Start-Sleep -Seconds 30 } else { Start-Sleep -Seconds 5 }
    } catch {
        Log ("launcher error: " + $_.Exception.Message)
        Start-Sleep -Seconds 10
    }
}

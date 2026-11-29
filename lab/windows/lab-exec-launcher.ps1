# lab-exec-launcher.ps1 — keep the executor alive.
#
# Task Scheduler can report the task as Ready after the action process exits
# (or after a transient failure), and it does not always restart it.  This
# launcher runs lab-exec.ps1 in a loop; if the executor returns or throws,
# it is started again after 5 seconds.  The task action points here.
$ErrorActionPreference = "Continue"
$log = "C:\ProgramData\lab\logs\lab-exec-launcher.log"

function Log([string]$m) {
    try {
        Add-Content -LiteralPath $log -Value ("[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m) -Encoding UTF8
    } catch { }
}

Log "launcher start"
while ($true) {
    try {
        & "C:\ProgramData\lab\lab-exec.ps1"
        Log "executor returned; restarting"
    } catch {
        Log ("executor threw: " + $_.Exception.GetType().FullName + ": " + $_.Exception.Message)
    }
    Start-Sleep -Seconds 5
}

#Requires -Version 5.1
#Requires -RunAsAdministrator
# verify-labops-boot.ps1 — post-reboot gate for the station.
#
# Run after a full Windows reboot to check that the boot chain came back:
# LABOPS-Agent -> loopback panel -> labd/executor -> overview/jobs.
# External LAN SSH 2222 still has to be checked from another machine.
#
# Usage:
#   powershell -File verify-labops-boot.ps1
param(
    [string]$Url = "http://127.0.0.1:8765/",
    [string]$StateDir = "C:\ProgramData\lab\labops",
    [int]$LabdPort = 2222
)

$ErrorActionPreference = "Stop"
$base = $Url.TrimEnd('/')
$checks = @()

function Add-Check([string]$Name, [bool]$Ok, [string]$Detail = "") {
    $script:checks += [pscustomobject]@{ name = $Name; ok = $Ok; detail = $Detail }
}

foreach ($taskName in @("LABOPS-Agent", "LAB-Executor")) {
    try {
        $task = Get-ScheduledTask -TaskName $taskName -ErrorAction Stop
        Add-Check ("task " + $taskName) ($task.State -eq "Running") ([string]$task.State)
    } catch {
        Add-Check ("task " + $taskName) $false $_.Exception.Message
    }
}

try {
    $listener = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction Stop)
    Add-Check "panel listener 8765" ($listener.Count -gt 0) ("listeners=" + $listener.Count)
} catch {
    Add-Check "panel listener 8765" $false $_.Exception.Message
}

try {
    $probe = Invoke-WebRequest -Uri ($base + "/api/status") -UseBasicParsing -TimeoutSec 5
    Add-Check "anonymous status is 401" $false ("got " + $probe.StatusCode)
} catch {
    $code = $null
    try { $code = [int]$_.Exception.Response.StatusCode } catch { }
    Add-Check "anonymous status is 401" ($code -eq 401) ("status=" + $code)
}

try {
    $cfgPath = Join-Path $StateDir "config.json"
    $raw = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8
    $cfg = $raw.TrimStart([char]0xFEFF) | ConvertFrom-Json
    $session = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    Invoke-RestMethod -Method Post -Uri ($base + "/api/login") -ContentType "application/json" `
        -Body (@{ token = [string]$cfg.ui_token } | ConvertTo-Json) -WebSession $session -TimeoutSec 10 | Out-Null
    $status = Invoke-RestMethod -Uri ($base + "/api/status") -WebSession $session -TimeoutSec 10
    Add-Check "panel login + status" ($status.mode -eq "controlled") ([string]$status.mode)
    $overview = Invoke-RestMethod -Uri ($base + "/api/overview") -WebSession $session -TimeoutSec 40
    Add-Check "labd overview" ($null -ne $overview.overview) ("queue=" + $overview.overview.queue + " running=" + $overview.overview.running)
    $jobs = Invoke-RestMethod -Uri ($base + "/api/jobs?limit=1") -WebSession $session -TimeoutSec 40
    Add-Check "jobs api" ($null -ne $jobs.jobs) ("count=" + @($jobs.jobs).Count)
} catch {
    Add-Check "panel login + status" $false $_.Exception.Message
}

try {
    # Mirrored WSL listeners are reachable through 127.0.0.1 but do not appear
    # in Windows' MSFT_NetTCPConnection table; probe with a real connect.
    $reachable = Test-NetConnection -ComputerName 127.0.0.1 -Port $LabdPort -InformationLevel Quiet -WarningAction SilentlyContinue
    Add-Check ("labd ssh reachable " + $LabdPort) ([bool]$reachable) ("reachable=" + [bool]$reachable)
} catch {
    Add-Check ("labd ssh reachable " + $LabdPort) $false $_.Exception.Message
}

$failed = @($checks | Where-Object { -not $_.ok })
[pscustomobject]@{
    ok = ($failed.Count -eq 0)
    checked_at = (Get-Date).ToString("o")
    checks = $checks
    failed = $failed.Count
    note = "external LAN SSH 2222 must be tested from another machine"
} | ConvertTo-Json -Depth 5

if ($failed.Count -gt 0) { exit 1 }

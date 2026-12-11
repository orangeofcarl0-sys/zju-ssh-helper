#Requires -Version 5.1
#Requires -RunAsAdministrator
# labops-snapshot.ps1 — break-glass snapshot list/restore for the station.
#
# Automatic rollback runs inside lab-exec.ps1 when a T1/T2 job fails. This
# script is the manual path for an administrator after a successful-but-wrong
# job, or for inspecting what a job snapshotted.
#
# Run elevated. Restore only accepts entries whose source is under the
# manifest's recorded cwd, so a tampered manifest cannot write arbitrary paths.
#
# Usage:
#   powershell -File labops-snapshot.ps1 -List
#   powershell -File labops-snapshot.ps1 -Restore 20261211-205527-80bd75be
#   powershell -File labops-snapshot.ps1 -Restore <job_id> -WhatIf
param(
    [switch]$List,
    [string]$Restore = "",
    [string]$LabHome = "C:\ProgramData\lab",
    [switch]$WhatIf
)

$ErrorActionPreference = "Stop"
$snapshotRoot = Join-Path $LabHome "snapshots"
$logPath = Join-Path $LabHome "logs\labops-snapshot.log"

function Write-SnapshotLog([string]$Message) {
    try {
        $line = "[{0}] {1}`r`n" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
        [IO.File]::AppendAllText($logPath, $line, [Text.Encoding]::UTF8)
    } catch { }
}

function Test-Under([string]$Path, [string]$Root) {
    if (-not $Path -or -not $Root) { return $false }
    $p = [IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
    $r = [IO.Path]::GetFullPath($Root).TrimEnd('\', '/')
    return ($p.Equals($r, [StringComparison]::OrdinalIgnoreCase) -or
        $p.StartsWith($r + "\", [StringComparison]::OrdinalIgnoreCase))
}

function Get-Manifest([string]$Dir) {
    $path = Join-Path $Dir "manifest.json"
    if (-not (Test-Path -LiteralPath $path)) { throw "manifest missing: $path" }
    return (Get-Content -LiteralPath $path -Raw | ConvertFrom-Json)
}

function Get-SnapshotItems {
    if (-not (Test-Path -LiteralPath $snapshotRoot)) { return @() }
    foreach ($dir in @(Get-ChildItem -LiteralPath $snapshotRoot -Directory -ErrorAction SilentlyContinue | Sort-Object Name)) {
        try {
            $manifest = Get-Manifest $dir.FullName
            [pscustomobject]@{
                job_id = [string]$manifest.job_id
                cwd = [string]$manifest.cwd
                created = [string]$manifest.created
                auto_rollback = [bool]$manifest.auto_rollback
                paths = @($manifest.paths).Count
                dir = $dir.FullName
            }
        } catch {
            [pscustomobject]@{
                job_id = $dir.Name
                cwd = ""
                created = ""
                auto_rollback = $false
                paths = 0
                dir = $dir.FullName
                error = $_.Exception.Message
            }
        }
    }
}

if ($List) {
    Get-SnapshotItems | ConvertTo-Json -Depth 5
    exit 0
}

if (-not $Restore) {
    Write-Host "usage: labops-snapshot.ps1 -List | -Restore <job_id> [-WhatIf]"
    exit 2
}

if ($Restore -notmatch '^[A-Za-z0-9._-]{1,80}$') {
    throw "invalid job id"
}
$jobDir = Join-Path $snapshotRoot $Restore
if (-not (Test-Path -LiteralPath $jobDir)) {
    throw ("snapshot not found: " + $jobDir)
}
$manifest = Get-Manifest $jobDir
$cwd = [string]$manifest.cwd
if (-not $cwd -or -not [IO.Path]::IsPathRooted($cwd)) {
    throw "manifest cwd is missing or not absolute"
}

$results = @()
foreach ($entry in @($manifest.paths)) {
    if (-not $entry.exists) { continue }
    $target = [string]$entry.target
    $source = [string]$entry.source
    if (-not $source -or -not $target) {
        throw "manifest entry missing source/target"
    }
    if (-not (Test-Under $target $jobDir)) {
        throw ("snapshot target escapes snapshot dir: " + $target)
    }
    if (-not (Test-Under $source $cwd)) {
        throw ("source is outside manifest cwd: " + $source)
    }
    if (-not (Test-Path -LiteralPath $target)) {
        throw ("snapshot payload missing: " + $target)
    }
    $existing = Get-Item -LiteralPath $source -Force -ErrorAction SilentlyContinue
    if ($existing -and ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw ("refusing to replace reparse point: " + $source)
    }
    $action = "restore " + $source
    if ($WhatIf) {
        $results += [pscustomobject]@{ source = $source; target = $target; applied = $false; what_if = $true }
        Write-Host ("[whatif] " + $action)
        continue
    }
    if (Test-Path -LiteralPath $source) {
        Remove-Item -LiteralPath $source -Recurse -Force
    }
    $parent = Split-Path -Parent $source
    if ($parent -and -not (Test-Path -LiteralPath $parent)) {
        New-Item -ItemType Directory -Force -Path $parent | Out-Null
    }
    Copy-Item -LiteralPath $target -Destination $source -Recurse -Force
    $results += [pscustomobject]@{ source = $source; target = $target; applied = $true; what_if = $false }
    Write-SnapshotLog ("restore " + $Restore + " " + $source + " <- " + $target)
}

if (-not $WhatIf) {
    Write-SnapshotLog ("restore complete " + $Restore + " paths=" + $results.Count)
}
$results | ConvertTo-Json -Depth 5

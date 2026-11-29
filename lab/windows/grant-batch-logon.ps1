#Requires -RunAsAdministrator
# Grant SeBatchLogonRight to labrunner.
#
# Task Scheduler runs "whether user is logged on or not" via a batch logon.
# A plain local user is not in SeBatchLogonRight by default (only
# Administrators / Backup Operators / Performance Log Users), so the task
# is accepted by schtasks /run but never actually starts.
#
# This script edits the exported local security policy and re-imports only
# the USER_RIGHTS area.  It is idempotent.
param(
    [string]$User = "labrunner"
)

$ErrorActionPreference = "Stop"
$account = Get-LocalUser -Name $User -ErrorAction Stop
$sid = $account.SID.Value

$inf = Join-Path $env:TEMP "secpol-lab.inf"
$sdb = Join-Path $env:TEMP "secpol-lab.sdb"
$inf2 = Join-Path $env:TEMP "secpol-lab2.inf"

secedit.exe /export /cfg $inf /quiet | Out-Null
$text = [IO.File]::ReadAllText($inf, [Text.Encoding]::Unicode)
$lines = $text -split "`r?`n"
$found = $false
$out = foreach ($line in $lines) {
    if ($line -match '^SeBatchLogonRight\s*=') {
        $found = $true
        if ($line -match [regex]::Escape($sid)) { $line } else { $line.TrimEnd() + "," + $sid }
    } else {
        $line
    }
}
if (-not $found) { $out = @($out) + ("SeBatchLogonRight = " + $sid) }
[IO.File]::WriteAllText($inf, ($out -join "`r`n"), [Text.Encoding]::Unicode)

secedit.exe /configure /db $sdb /cfg $inf /areas USER_RIGHTS /quiet
Write-Host ("secedit configure exit=" + $LASTEXITCODE)

secedit.exe /export /cfg $inf2 /quiet | Out-Null
Get-Content -LiteralPath $inf2 | Select-String "SeBatchLogonRight"

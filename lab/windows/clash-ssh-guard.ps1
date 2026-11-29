# clash-ssh-guard.ps1 - keep SSH reachable while Clash Verge TUN is active.
#
# Clash Verge / mihomo (TUN mode) creates an inbound Block rule called
# "verge-mihomo" with LocalPort=Any and RemoteAddr=Any.  Windows Firewall
# evaluates Block before Allow, so the lab SSH Allow rules stop working: every
# external connection times out while loopback still answers.
#
# This script re-carves TCP 22 and 2222 out of that block rule.  It runs as a
# scheduled task (LAB-ClashSSHGuard) at startup and once a minute, because
# Clash recreates the rule every time TUN is enabled.
#
# Exit code is always 0 so Task Scheduler does not flag the task as failed.

$ErrorActionPreference = 'SilentlyContinue'

$logPath = 'C:\ProgramData\lab\logs\clash-ssh-guard.log'
$carve   = @('1-21', '23-2221', '2223-65535')
$want    = $carve -join ','

$rules = Get-NetFirewallRule -DisplayName 'verge-mihomo*' |
         Where-Object { (($_ | Get-NetFirewallPortFilter).Protocol) -eq 'TCP' }

if (-not $rules) { exit 0 }

foreach ($rule in $rules) {
    $filter  = $rule | Get-NetFirewallPortFilter
    $current = @($filter.LocalPort) -join ','
    if ($current -eq $want) { continue }

    $filter | Set-NetFirewallPortFilter -LocalPort $carve
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Add-Content -Path $logPath -Value ('{0} carve applied on "{1}" (was: {2})' -f $stamp, $rule.DisplayName, $current) -Encoding UTF8

    $all = @(Get-Content -Path $logPath)
    if ($all.Count -gt 200) {
        $all | Select-Object -Last 100 | Set-Content -Path $logPath -Encoding UTF8
    }
}

exit 0

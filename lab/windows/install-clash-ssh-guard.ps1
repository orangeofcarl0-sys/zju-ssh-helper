# install-clash-ssh-guard.ps1 - register the LAB-ClashSSHGuard scheduled task.
#
# Run as administrator on the workstation.  Idempotent: re-running replaces the
# task definition and re-applies the carve-out.
#
# The task runs C:\ProgramData\lab\clash-ssh-guard.ps1 as SYSTEM at startup and
# once a minute, so that a Clash Verge TUN session cannot silently re-block the
# SSH ports.

$ErrorActionPreference = 'Stop'

$guardScript = 'C:\ProgramData\lab\clash-ssh-guard.ps1'
$taskName    = 'LAB-ClashSSHGuard'

if (-not (Test-Path $guardScript)) {
    throw "missing $guardScript - copy clash-ssh-guard.ps1 there first"
}

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument ('-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}"' -f $guardScript)

$atStartup = New-ScheduledTaskTrigger -AtStartup
$everyMin = New-ScheduledTaskTrigger -Once -At (Get-Date) `
    -RepetitionInterval (New-TimeSpan -Minutes 1) `
    -RepetitionDuration (New-TimeSpan -Days 3650)

$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $taskName -Action $action `
    -Trigger @($atStartup, $everyMin) -Settings $settings -User 'SYSTEM' `
    -Description 'Keep SSH ports carved out of Clash Verge inbound block rules' -Force | Out-Null

Start-ScheduledTask -TaskName $taskName
Start-Sleep -Seconds 2

Write-Output '--- task ---'
Get-ScheduledTask -TaskName $taskName | Select-Object TaskName, State | Format-Table -AutoSize

Write-Output '--- verge-mihomo rules ---'
Get-NetFirewallRule -DisplayName 'verge-mihomo*' | ForEach-Object {
    $pf = $_ | Get-NetFirewallPortFilter
    [pscustomobject]@{
        Rule  = $_.DisplayName
        Proto = ($pf.Protocol -join ',')
        Port  = (@($pf.LocalPort) -join ',')
    }
} | Format-Table -AutoSize

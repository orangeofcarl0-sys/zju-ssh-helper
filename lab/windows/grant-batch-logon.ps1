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

# 幂等短路：先导出当前策略，已经包含这个 SID 就直接成功返回。
# 这样重复安装不会再去碰 secedit /configure（它在本地化模板/策略被锁时会 exit 1，
# 而权限其实早就授过了——之前的实现会让整个安装失败）。
secedit.exe /export /cfg $inf2 /quiet | Out-Null
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $inf2)) {
    throw ("secedit /export 失败（exit " + $LASTEXITCODE + "）")
}
$current = Get-Content -LiteralPath $inf2 | Select-String "SeBatchLogonRight"
# 策略里既可能写成账户名（labrunner），也可能写成 *SID；两种都算已授权。
# 只按裸 SID 判断会漏掉按名字授权的情况，然后重复导入并触发 secedit 的解析错误。
$alreadyByName = $current -and ($current.Line -match ('(^|[=,]\s*)' + [regex]::Escape($User) + '\s*(,|$)'))
$alreadyBySid = $current -and ($current.Line -match [regex]::Escape('*' + $sid))
if ($alreadyByName -or $alreadyBySid) {
    Write-Host ("SeBatchLogonRight already contains " + $User + " (*" + $sid + ")")
    $current
    exit 0
}

secedit.exe /export /cfg $inf /quiet | Out-Null
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $inf)) {
    throw ("secedit /export 失败（exit " + $LASTEXITCODE + "）")
}
$text = [IO.File]::ReadAllText($inf, [Text.Encoding]::Unicode)
$lines = $text -split "`r?`n"
$found = $false
$out = foreach ($line in $lines) {
    if ($line -match '^SeBatchLogonRight\s*=') {
        $found = $true
        if ($line -match [regex]::Escape($sid)) { $line } else { $line.TrimEnd() + ",*" + $sid }
    } else {
        $line
    }
}
if (-not $found) { $out = @($out) + ("SeBatchLogonRight = *" + $sid) }
[IO.File]::WriteAllText($inf, ($out -join "`r`n"), [Text.Encoding]::Unicode)

secedit.exe /configure /db $sdb /cfg $inf /areas USER_RIGHTS /quiet
if ($LASTEXITCODE -ne 0) {
    throw ("secedit /configure 失败（exit " + $LASTEXITCODE + "）——模板/区域名可能被本地化，或策略被域 GPO 锁定")
}
Write-Host ("secedit configure exit=" + $LASTEXITCODE)

secedit.exe /export /cfg $inf2 /quiet | Out-Null
$verified = (Get-Content -LiteralPath $inf2 | Select-String "SeBatchLogonRight")
if (-not ($verified -and (($verified.Line -match [regex]::Escape($sid)) -or
        ($verified.Line -match ('(^|[=,]\s*)' + [regex]::Escape($User) + '\s*(,|$)'))))) {
    throw ("SeBatchLogonRight 未包含 $User/*$sid（可能被域策略覆盖）")
}
$verified

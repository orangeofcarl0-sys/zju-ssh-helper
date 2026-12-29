# install-enroll-firewall.ps1 — 为 lab-enroll 放行 Windows 防火墙入站端口。
#
# 来源地址从本机已有的限制来源的入站允许规则复制（默认找 SSH 2222 端口的规则），
# 避免在脚本里硬编码校园网网段或某台机器的规则名。需要管理员 PowerShell；
# -Plan 只读预览，-Remove 移除规则。
param(
    [int]$Port = 8787,
    [string]$RuleName = "ZJU-WSL-ENROLL-8787",
    [int]$ReferencePort = 2222,
    [switch]$Plan,
    [switch]$Remove
)

$ErrorActionPreference = "Stop"

function Require-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "请以管理员身份运行 PowerShell（右键 -> 以管理员身份运行）。"
    }
}

if (-not $Plan) { Require-Admin }

if ($Remove) {
    if ($Plan) {
        Write-Host "[plan] remove firewall rule '$RuleName'"
        exit 0
    }
    $existing = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
    if ($existing) {
        Remove-NetFirewallRule -DisplayName $RuleName
        Write-Host "[i] removed firewall rule '$RuleName'"
    } else {
        Write-Host "[i] firewall rule '$RuleName' not found"
    }
    exit 0
}

if ($Port -eq $ReferencePort) { throw "新端口不能等于参考端口 $ReferencePort" }

# Find enabled inbound Allow rules listening on ReferencePort and pick one whose
# RemoteAddress is restricted (not Any / 0.0.0.0/0 / *). Enumerate rules first:
# direct Get-NetFirewallPortFilter enumeration needs elevation even for -Plan.
$rules = @(Get-NetFirewallRule -ErrorAction SilentlyContinue |
    Where-Object { $_.Enabled -eq "True" -and $_.Direction -eq "Inbound" -and $_.Action -eq "Allow" })
$candidates = @()
foreach ($rule in $rules) {
    $pfs = @($rule | Get-NetFirewallPortFilter -ErrorAction SilentlyContinue)
    $matchesPort = $false
    foreach ($pf in $pfs) {
        if ($pf.Protocol -eq "TCP" -and (@($pf.LocalPort) -contains ([string]$ReferencePort))) {
            $matchesPort = $true
            break
        }
    }
    if (-not $matchesPort) { continue }
    $addr = @(($rule | Get-NetFirewallAddressFilter).RemoteAddress)
    if ($addr.Count -eq 0) { continue }
    if (($addr -contains "Any") -or ($addr -contains "0.0.0.0/0") -or ($addr -contains "*")) { continue }
    $candidates += [pscustomobject]@{ Rule = $rule; Addresses = $addr }
}
if ($candidates.Count -eq 0) {
    throw "找不到限制来源地址的 TCP $ReferencePort 入站允许规则；请确认现有 SSH 防火墙规则，或用 -ReferencePort 指定其他已限源端口。"
}
$ref = $candidates[0]

if ($Plan) {
    Write-Host "[plan] allow inbound TCP $Port as rule '$RuleName'"
    Write-Host ("[plan] source addresses: copy {0} entries from rule '{1}'" -f $ref.Addresses.Count, $ref.Rule.DisplayName)
    exit 0
}

$existing = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
if ($existing) {
    Remove-NetFirewallRule -DisplayName $RuleName
}
New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Action Allow -Protocol TCP `
    -LocalPort ([string]$Port) -RemoteAddress $ref.Addresses -Profile Any -Enabled True | Out-Null
Write-Host ("[i] added firewall rule '{0}': inbound TCP {1} from {2} source range(s) copied from '{3}'" -f `
    $RuleName, $Port, $ref.Addresses.Count, $ref.Rule.DisplayName)

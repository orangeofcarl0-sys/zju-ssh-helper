# lab-mcp/install.ps1 — install lab-mcp and generate an MCP client config.
#
# This script is public: it contains no workstation address, account or key.
# Connection values come from -Config (default: ..\group\config.local.json).
#
# Usage:
#   .\install.ps1 -User <linux-user>
#   .\install.ps1 -User <linux-user> -Workspace "<DATA_ROOT_WIN>\<user>"
#   .\install.ps1 -User <linux-user> -Config <path> -Key <path> -Test
#   .\install.ps1 -User <linux-user> -Dest <dir> -DryRun
#   .\install.ps1 -User <linux-user> -SshHost lab2 -NoSshConfig
param(
    [Parameter(Mandatory = $true)][string]$User,
    [string]$Key = "",
    [string]$Config = "",
    [string]$Dest = "",
    [string]$Workspace = "",
    [string]$SshHost = "lab",
    [switch]$NoSshConfig,
    [switch]$Test,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$Here = $PSScriptRoot

if (-not $Config) { $Config = Join-Path (Split-Path -Parent $Here) 'group\config.local.json' }
if (-not $Key) { $Key = Join-Path $env:USERPROFILE '.ssh\lab_ed25519' }
if (-not $Dest) {
    if ($env:LOCALAPPDATA) { $Dest = Join-Path $env:LOCALAPPDATA 'lab-mcp' }
    else { $Dest = Join-Path $env:USERPROFILE 'AppData\Local\lab-mcp' }
}
if ($Key -like '~*') { $Key = Join-Path $env:USERPROFILE $Key.Substring(1).TrimStart('\', '/') }
if ($Key) { $Key = [System.IO.Path]::GetFullPath($Key) }

function Stop-Install([string]$Message) { throw $Message }

$User = $User.Trim()
if (-not $User -or $User -match '[\s@]' -or $User -notmatch '^[A-Za-z0-9._-]+$') {
    Stop-Install '-User must be your Linux username (letters, digits, dot, underscore or hyphen).'
}
$SshHost = $SshHost.Trim()
if (-not $SshHost -or $SshHost -notmatch '^[A-Za-z0-9._-]+$') {
    Stop-Install '-SshHost must be a simple alias (letters, digits, dot, underscore or hyphen).'
}

if (-not (Test-Path -LiteralPath $Config)) {
    Stop-Install ("config not found: {0}`nGet config.local.json from the lab admin, or pass -Config <path>." -f $Config)
}
$Config = (Resolve-Path -LiteralPath $Config).Path
try {
    $conn = Get-Content -LiteralPath $Config -Raw -Encoding UTF8 | ConvertFrom-Json
} catch {
    Stop-Install ("config is not valid JSON: {0}`n{1}" -f $Config, $_.Exception.Message)
}
foreach ($k in @('lab_host', 'lab_port', 'remote_client')) {
    if (-not $conn.$k) { Stop-Install ("config missing key: {0} ({1})" -f $k, $Config) }
}
$labHost = [string]$conn.lab_host
$labPort = [string]$conn.lab_port
$remoteClient = [string]$conn.remote_client
if ($labHost -match '^<.*>$') {
    Stop-Install ("config still has a placeholder lab_host: {0}" -f $labHost)
}

# Workspace is optional. -Workspace wins; otherwise derive from the optional
# workspace_root in config. It is a workstation Windows path, not a local path.
if (-not $Workspace -and $conn.workspace_root) {
    $root = [string]$conn.workspace_root
    if ($root -match '^<.*>$') {
        Stop-Install ("config still has a placeholder workspace_root: {0}" -f $root)
    }
    $Workspace = $root.TrimEnd('\', '/') + '\' + $User
}
if ($Workspace) {
    $Workspace = $Workspace.Trim()
    if ($Workspace -match '^<.*>$') {
        Stop-Install ("workspace is still a placeholder: {0}" -f $Workspace)
    }
    if ($Workspace -notmatch '^[A-Za-z]:[\\/]' -and $Workspace -notmatch '^\\\\') {
        Stop-Install ("workspace must be a Windows absolute path: {0}" -f $Workspace)
    }
    $Workspace = $Workspace.Replace('/', '\')
    if ($Workspace -notmatch '^[A-Za-z]:\\$') {
        $Workspace = $Workspace.TrimEnd('\')
    }
}

$tool = Join-Path $Here 'lab_mcp.py'
if (-not (Test-Path -LiteralPath $tool)) { Stop-Install ("missing {0}" -f $tool) }
$sums = Join-Path $Here 'SHA256SUMS.txt'
if (-not (Test-Path -LiteralPath $sums)) { Stop-Install ("missing {0}" -f $sums) }

$match = Select-String -LiteralPath $sums -Pattern '(\S+)\s+lab_mcp\.py$' | Select-Object -First 1
if (-not $match) { Stop-Install 'SHA256SUMS.txt has no lab_mcp.py entry.' }
$expected = $match.Matches[0].Groups[1].Value.ToLowerInvariant()
$actual = (Get-FileHash -LiteralPath $tool -Algorithm SHA256).Hash.ToLowerInvariant()
if ($expected -ne $actual) {
    Stop-Install ("lab_mcp.py checksum mismatch`n  expected {0}`n  actual   {1}`nRe-download the tool/zip." -f $expected, $actual)
}

$pyCmd = $null
$pyArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) { $pyCmd = 'py'; $pyArgs = @('-3') }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $pyCmd = 'python'; $pyArgs = @() }
else { Stop-Install 'Python 3 not found in PATH (neither py nor python).' }

$target = Join-Path $Dest 'lab_mcp.py'
$configOut = Join-Path $Dest 'mcp-config.json'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'

$mcpEnv = [ordered]@{
    LAB_HOST          = $labHost
    LAB_PORT          = $labPort
    LAB_USER          = $User
    LAB_KEY           = $Key
    LAB_REMOTE_CLIENT = $remoteClient
}
if ($Workspace) { $mcpEnv['LAB_WORKSPACE'] = $Workspace }

$mcp = [ordered]@{
    mcpServers = [ordered]@{
        lab = [ordered]@{
            command = $pyCmd
            args    = @($pyArgs + @($target))
            env     = $mcpEnv
        }
    }
}
$json = $mcp | ConvertTo-Json -Depth 10

function Get-LabSshConfigBlock {
    $identity = $Key.Replace('\', '/')
    if ($identity -match '\s') { $identity = '"' + $identity + '"' }
    @"
# >>> lab-mcp managed >>>
Host $SshHost
    HostName $labHost
    Port $labPort
    User $User
    IdentityFile $identity
    IdentitiesOnly yes
    ServerAliveInterval 15
    ServerAliveCountMax 3
# <<< lab-mcp managed <<<
"@
}

function Write-LabSshConfig {
    param([switch]$WhatIfOnly, [switch]$CheckOnly)
    $sshDir = Join-Path $env:USERPROFILE '.ssh'
    $sshConfig = Join-Path $sshDir 'config'
    $block = Get-LabSshConfigBlock
    $existing = ''
    if (Test-Path -LiteralPath $sshConfig) {
        $existing = [System.IO.File]::ReadAllText($sshConfig)
    }
    $pattern = '(?s)# >>> lab-mcp managed >>>.*?# <<< lab-mcp managed <<<\r?\n?'
    $rest = [regex]::Replace($existing, $pattern, '')
    if ($rest -match ('(?mi)^\s*Host\s+.*\b' + [regex]::Escape($SshHost) + '\b')) {
        Stop-Install ("~/.ssh/config already has an unmanaged Host {0}; use -SshHost <other> or merge manually." -f $SshHost)
    }
    if ($CheckOnly) { return }
    $prefix = $rest.TrimEnd()
    $new = if ($prefix) { $prefix + "`n`n" + $block + "`n" } else { $block + "`n" }
    if ($WhatIfOnly) {
        Write-Host ("[dry] ssh    : {0} (Host {1})" -f $sshConfig, $SshHost)
        Write-Host $block
        return
    }
    if (-not (Test-Path -LiteralPath $sshDir)) {
        New-Item -ItemType Directory -Force -Path $sshDir | Out-Null
    }
    if ($existing -and $new -ne $existing) {
        Copy-Item -LiteralPath $sshConfig -Destination ("{0}.bak-{1}" -f $sshConfig, $stamp) -Force
    }
    [System.IO.File]::WriteAllText($sshConfig, $new, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host ("[i] ssh config {0}: Host {1}" -f $sshConfig, $SshHost)
}

if ($DryRun) {
    Write-Host '[dry] lab-mcp install'
    Write-Host ("[dry] config : {0}" -f $Config)
    Write-Host ("[dry] tool   : {0}" -f $tool)
    Write-Host ("[dry] dest   : {0}" -f $target)
    Write-Host ("[dry] mcp    : {0}" -f $configOut)
    Write-Host ("[dry] python : {0} {1}" -f $pyCmd, ($pyArgs -join ' '))
    if ($Workspace) { Write-Host ("[dry] workspace: {0}" -f $Workspace) }
    if (-not $NoSshConfig) { Write-LabSshConfig -WhatIfOnly }
    Write-Host ''
    Write-Host $json
    return
}

if (-not $NoSshConfig) { Write-LabSshConfig -CheckOnly }

if (-not (Test-Path -LiteralPath $Dest)) {
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
}
foreach ($f in @($target, $configOut)) {
    if (Test-Path -LiteralPath $f) {
        Copy-Item -LiteralPath $f -Destination ("{0}.bak-{1}" -f $f, $stamp) -Force
    }
}
Copy-Item -LiteralPath $tool -Destination $target -Force
[System.IO.File]::WriteAllText($configOut, $json, (New-Object System.Text.UTF8Encoding($false)))
if (-not $NoSshConfig) { Write-LabSshConfig }

Write-Host ("[i] installed {0}" -f $target)
Write-Host ("[i] generated {0}" -f $configOut)
Write-Host ''
Write-Host 'Add this mcpServers block to your MCP client config, then restart the client:'
Write-Host ''
Write-Host $json
Write-Host ''

if (-not (Test-Path -LiteralPath $Key)) {
    Write-Warning ("private key not found: {0} (config generated anyway; use -Key to point at it)" -f $Key)
}

if ($Test) {
    $ssh = (Get-Command ssh -ErrorAction SilentlyContinue).Source
    if (-not $ssh) { Stop-Install 'ssh not found in PATH.' }
    $remoteCmd = "$remoteClient --call hello '{}'"
    & $ssh -T -p $labPort -i $Key -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=10 "$User@$labHost" $remoteCmd
    if ($LASTEXITCODE -ne 0) {
        Stop-Install ("-Test failed (exit {0}). Connect once manually to accept the host key, then retry." -f $LASTEXITCODE)
    }
}

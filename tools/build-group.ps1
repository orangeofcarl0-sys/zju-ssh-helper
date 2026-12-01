# build-group.ps1 — package the PRIVATE group distribution.
#
# The zip contains the public lab-mcp tool plus the private group/config.local.json
# and member docs. Never commit the zip; send it through a private channel.
param(
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$src = Join-Path $root 'lab-mcp'
$groupConfig = Join-Path $root 'group\config.local.json'
if (-not $OutDir) { $OutDir = Join-Path $root 'dist' }

# Compress-Archive (PS 5.1) writes `dir\file` entries; macOS/Linux unzip then
# creates one file literally named `dir\file`. Write `/` separators instead.
function New-CleanZip {
    param([string]$SourceDir, [string]$ZipPath)
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path -LiteralPath $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }
    $base = (Resolve-Path -LiteralPath $SourceDir).Path.TrimEnd('\', '/')
    $zip = [System.IO.Compression.ZipFile]::Open($ZipPath, [System.IO.Compression.ZipArchiveMode]::Create)
    try {
        Get-ChildItem -LiteralPath $base -Recurse -File | ForEach-Object {
            $rel = $_.FullName.Substring($base.Length + 1).Replace('\', '/')
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $zip, $_.FullName, $rel,
                [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
        }
    }
    finally { $zip.Dispose() }
}

if (-not (Test-Path -LiteralPath $groupConfig)) {
    throw "missing $groupConfig. Create group/ from group.example/ first."
}
$conn = Get-Content -LiteralPath $groupConfig -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($k in @('lab_host', 'lab_port', 'remote_client')) {
    if (-not $conn.$k) { throw "group/config.local.json missing key: $k" }
}
if ([string]$conn.lab_host -match '^<.*>$') {
    throw 'group/config.local.json still has a placeholder lab_host.'
}
if ($conn.workspace_root) {
    $wr = [string]$conn.workspace_root
    if ($wr -match '^<.*>$') {
        throw 'group/config.local.json still has a placeholder workspace_root.'
    }
    if ($wr -notmatch '^[A-Za-z]:[\\/]' -and $wr -notmatch '^\\\\') {
        throw "group/config.local.json workspace_root must be a Windows absolute path: $wr"
    }
}

$tool = Join-Path $src 'lab_mcp.py'
$text = [System.IO.File]::ReadAllText($tool)
$m = [regex]::Match($text, 'SERVER_INFO\s*=\s*\{[^}]*"version":\s*"([^"]+)"')
if (-not $m.Success) { throw 'cannot read SERVER_INFO.version from lab_mcp.py' }
$version = $m.Groups[1].Value

# Verify the public tool checksum before bundling it with a private config.
$hash = (Get-FileHash -LiteralPath $tool -Algorithm SHA256).Hash.ToLowerInvariant()
$sums = Join-Path $src 'SHA256SUMS.txt'
if (-not (Test-Path -LiteralPath $sums)) { throw "missing $sums" }
$expected = (Get-Content -LiteralPath $sums -Raw).Trim()
if ($expected -ne "$hash  lab_mcp.py") {
    throw 'lab_mcp.py checksum mismatch; run build-lab-mcp.ps1 -UpdateChecksums.'
}

if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
$stage = Join-Path $OutDir '_stage-group'
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null
$lmStage = Join-Path $stage 'lab-mcp'
$grpStage = Join-Path $stage 'group'
$docStage = Join-Path $stage 'docs'
New-Item -ItemType Directory -Force -Path $lmStage, $grpStage, $docStage | Out-Null

foreach ($f in @('README.md', 'lab_mcp.py', 'install.ps1', 'install.sh', 'config.example.json', 'SHA256SUMS.txt')) {
    Copy-Item -LiteralPath (Join-Path $src $f) -Destination (Join-Path $lmStage $f) -Force
}
Copy-Item -LiteralPath $groupConfig -Destination (Join-Path $grpStage 'config.local.json') -Force

$docs = @(
    'MCP-QUICKSTART.md',
    'RELEASES.md',
    'MCP-ONBOARDING-MANUAL.md',
    'MCP-MEMBER-GUIDE.md',
    'ONBOARDING-PROMPT.md',
    'MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md',
    'P1-STATUS.md'
)
foreach ($d in $docs) {
    $p = Join-Path $root ("docs\{0}" -f $d)
    if (-not (Test-Path -LiteralPath $p)) { throw "missing docs/$d" }
    Copy-Item -LiteralPath $p -Destination (Join-Path $docStage $d) -Force
}

$readme = @"
lab-mcp $version — 组内包（私有，勿外传）

1. Windows:
     cd lab-mcp
     .\install.ps1 -User <你的Linux用户名>

   macOS / Linux:
     cd lab-mcp
     ./install.sh --user <你的Linux用户名>

2. 把安装器打印的 mcpServers 块合并进 MCP 客户端配置，重启客户端。
3. 先看 docs/MCP-QUICKSTART.md。

本包已包含 group/config.local.json（真实工作站连接参数），
安装器会自动读取；配置里的 workspace_root 会派生每个人的 LAB_WORKSPACE。
需要覆盖工作区时加 -Workspace "<DATA_ROOT_WIN>\<用户名>"。
不要把它提交到仓库或发到公开渠道。

docs/ 是成员文档副本；其中指向仓库其他目录（如 ../client/）的链接，
需要回到公开仓库查看。
"@
[System.IO.File]::WriteAllText((Join-Path $stage 'README.txt'), ($readme -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding($false)))

Get-ChildItem -LiteralPath $stage -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

$zip = Join-Path $OutDir ("group-{0}.zip" -f $version)
New-CleanZip -SourceDir $stage -ZipPath $zip
Remove-Item -LiteralPath $stage -Recurse -Force

$zipHash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
[System.IO.File]::WriteAllText("$zip.sha256", ("{0}  {1}`n" -f $zipHash, (Split-Path -Leaf $zip)), (New-Object System.Text.UTF8Encoding($false)))

Write-Host ("[i] group {0} (PRIVATE)" -f $version)
Write-Host ("[i] {0}  {1:N0} bytes" -f $zip, (Get-Item -LiteralPath $zip).Length)
Write-Host ("[i] sha256 {0}" -f $zipHash)
Write-Host '[i] contents: lab-mcp/ + group/config.local.json + docs/ + README.txt'

# build-lab-mcp.ps1 — package the public lab-mcp tool (no private values).
#
# Default: verify lab-mcp/SHA256SUMS.txt and build dist/lab-mcp-<ver>.zip.
# -UpdateChecksums: rewrite SHA256SUMS.txt from lab_mcp.py (maintainers).
param(
    [switch]$UpdateChecksums,
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$src = Join-Path $root 'lab-mcp'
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

$tool = Join-Path $src 'lab_mcp.py'
if (-not (Test-Path -LiteralPath $tool)) { throw "missing $tool" }

$text = [System.IO.File]::ReadAllText($tool)
$m = [regex]::Match($text, 'SERVER_INFO\s*=\s*\{[^}]*"version":\s*"([^"]+)"')
if (-not $m.Success) { throw 'cannot read SERVER_INFO.version from lab_mcp.py' }
$version = $m.Groups[1].Value

$hash = (Get-FileHash -LiteralPath $tool -Algorithm SHA256).Hash.ToLowerInvariant()
$sums = Join-Path $src 'SHA256SUMS.txt'
$line = "$hash  lab_mcp.py"
if ($UpdateChecksums) {
    [System.IO.File]::WriteAllText($sums, $line + "`n", (New-Object System.Text.UTF8Encoding($false)))
    Write-Host ("[i] wrote {0}" -f $sums)
}
else {
    if (-not (Test-Path -LiteralPath $sums)) { throw "missing $sums (run with -UpdateChecksums)" }
    $actual = (Get-Content -LiteralPath $sums -Raw).Trim()
    if ($actual -ne $line) {
        throw ("lab_mcp.py checksum mismatch:`n  file: {0}`n  sums: {1}`nRun build-lab-mcp.ps1 -UpdateChecksums." -f $line, $actual)
    }
}

$required = @('README.md', 'lab_mcp.py', 'install.ps1', 'install.sh', 'config.example.json', 'SHA256SUMS.txt')
foreach ($f in $required) {
    if (-not (Test-Path -LiteralPath (Join-Path $src $f))) { throw "missing lab-mcp/$f" }
}

if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
$stage = Join-Path $OutDir '_stage-lab-mcp'
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
# Keep a top-level lab-mcp/ folder so the archive layout matches the repo and
# the group zip (both use `cd lab-mcp`), instead of spilling files at zip root.
$lmStage = Join-Path $stage 'lab-mcp'
New-Item -ItemType Directory -Force -Path $lmStage | Out-Null
foreach ($f in $required) {
    Copy-Item -LiteralPath (Join-Path $src $f) -Destination (Join-Path $lmStage $f) -Force
}
$tests = Join-Path $src 'tests'
if (Test-Path -LiteralPath $tests) {
    Copy-Item -LiteralPath $tests -Destination (Join-Path $lmStage 'tests') -Recurse -Force
}
Get-ChildItem -LiteralPath $lmStage -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

$zip = Join-Path $OutDir ("lab-mcp-{0}.zip" -f $version)
New-CleanZip -SourceDir $stage -ZipPath $zip
Remove-Item -LiteralPath $stage -Recurse -Force

$zipHash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
$shaPath = "$zip.sha256"
[System.IO.File]::WriteAllText($shaPath, ("{0}  {1}`n" -f $zipHash, (Split-Path -Leaf $zip)), (New-Object System.Text.UTF8Encoding($false)))

Write-Host ("[i] lab-mcp {0}" -f $version)
Write-Host ("[i] {0}  {1:N0} bytes" -f $zip, (Get-Item -LiteralPath $zip).Length)
Write-Host ("[i] sha256 {0}" -f $zipHash)
Write-Host '[i] contents:'
Write-Host '     lab-mcp/'
Get-ChildItem -LiteralPath $src -File | Where-Object { $required -contains $_.Name } | ForEach-Object { Write-Host ("     lab-mcp/{0}" -f $_.Name) }
if (Test-Path -LiteralPath $tests) { Write-Host '     lab-mcp/tests/' }

# build-release.ps1 — build the public GitHub Release assets.
#
# Produces (in dist/release/v<version>/):
#   zju-ssh-helper-v<version>.zip       full public source snapshot
#   zju-ssh-v<client>-windows.zip       client packages
#   zju-ssh-v<client>-macos.zip
#   lab-mcp-<mcp>.zip                   standalone MCP tool
#   SHA256SUMS.txt                      all assets (LF)
#   RELEASE-NOTES.md                    release body (not uploaded)
#
# Requirements: clean worktree, public-privacy.ps1 must report 0 blockers.
# Never include group/ (it is gitignored and the archive uses `git archive`).
param(
    [string]$Version,
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $Version) { $Version = Get-Date -Format 'yyyy.MM.dd' }
$tag = "v$Version"
if (-not $OutDir) { $OutDir = Join-Path $root ("dist\release\$tag") }

# Read the MCP version from source so the release notes cannot drift again.
$labMcpSource = Join-Path $root 'lab-mcp\lab_mcp.py'
$mcpMatch = [regex]::Match(
    [System.IO.File]::ReadAllText($labMcpSource),
    'SERVER_INFO\s*=\s*\{[^}]*"version":\s*"([^"]+)"')
if (-not $mcpMatch.Success) { throw 'cannot read SERVER_INFO.version from lab-mcp/lab_mcp.py' }
$mcpVersion = $mcpMatch.Groups[1].Value

$dirty = & git -C $root status --porcelain
if ($dirty) { throw 'worktree is not clean; commit first so the release matches HEAD' }

Write-Host '[i] public privacy audit'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'tools\public-privacy.ps1')
if ($LASTEXITCODE -ne 0) { throw 'public-privacy.ps1 reported blockers; release aborted' }

if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }

Write-Host '[i] client packages'
# package.ps1 clears OutDir, so run it before the other artifacts.
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'client\release\package.ps1') -OutDir $OutDir
if ($LASTEXITCODE -ne 0) { throw 'client package.ps1 failed' }

Write-Host '[i] lab-mcp package'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'tools\build-lab-mcp.ps1') -OutDir $OutDir
if ($LASTEXITCODE -ne 0) { throw 'build-lab-mcp.ps1 failed' }

Write-Host '[i] full public source snapshot'
$fullZip = Join-Path $OutDir ("zju-ssh-helper-{0}.zip" -f $tag)
if (Test-Path -LiteralPath $fullZip) { Remove-Item -LiteralPath $fullZip -Force }
& git -C $root archive --format=zip --prefix="zju-ssh-helper-$tag/" -o $fullZip HEAD
if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }

# Per-artifact .sha256 files are redundant; publish one combined SHA256SUMS.txt.
Get-ChildItem -LiteralPath $OutDir -Filter '*.sha256' -File | Remove-Item -Force

$lines = @()
foreach ($zip in Get-ChildItem -LiteralPath $OutDir -Filter '*.zip' -File | Sort-Object Name) {
    $hash = (Get-FileHash -LiteralPath $zip.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    $lines += ('{0}  {1}' -f $hash, $zip.Name)
}
$sums = Join-Path $OutDir 'SHA256SUMS.txt'
[System.IO.File]::WriteAllText($sums, (($lines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))

$notes = @"
## zju-ssh-helper $tag

公开工具发布。完整说明见 `docs/RELEASES.md`。

### 资产

| 文件 | 用途 |
|---|---|
| ``zju-ssh-helper-$tag.zip`` | 完整公开源码快照（client + lab-mcp + lab + docs） |
| ``zju-ssh-v1.5.1-windows.zip`` | Windows 客户端 |
| ``zju-ssh-v1.5.1-macos.zip`` | macOS / Linux 客户端 |
| ``lab-mcp-$mcpVersion.zip`` | 独立 MCP 工具（组员需另配 group/config.local.json） |
| ``SHA256SUMS.txt`` | 完整性校验 |

### 组员

1. 下载完整包或对应工具 zip；
2. 向管理员要 `group/config.local.json`，放到 `group/`；
3. ``cd lab-mcp`` 后运行 ``install.ps1`` / ``install.sh``。

`group/` 配置不在公开 Release 中；group 成员请使用管理员私下发的
``group-<ver>.zip``，或只领取 ``config.local.json``。
"@
[System.IO.File]::WriteAllText((Join-Path $OutDir 'RELEASE-NOTES.md'), ($notes -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding($false)))

Write-Host ("[i] release assets in {0}" -f $OutDir)
Get-ChildItem -LiteralPath $OutDir -File | Sort-Object Name | ForEach-Object { Write-Host ("     {0}" -f $_.Name) }

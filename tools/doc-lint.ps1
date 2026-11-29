# doc-lint.ps1 — 文档与代码的一致性门
#
# 为什么需要：文档已经出现过"三套版本号、七个过期路径、引用不存在的脚本"，
# 而组员接入只靠文档。这里只查机器能判定的四类事实，不做文风检查。
#
# 用法: powershell -File tools\doc-lint.ps1    （退出码 = 失败项数）
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$fail = 0

function Bad([string]$m) { Write-Host ("[FAIL] " + $m); $script:fail++ }
function Ok([string]$m) { Write-Host ("[ ok ] " + $m) }
# PS 5.1 对无 BOM 的 UTF-8 默认按 ANSI 读，中文会变乱码，导致"匹配不到"的假失败。
function Read-Doc([string]$Path) { Get-Content -LiteralPath $Path -Raw -Encoding UTF8 }

$docFiles = @()
foreach ($p in @('docs', 'lab', 'client')) {
    $dir = Join-Path $root $p
    if (Test-Path $dir) { $docFiles += @(Get-ChildItem -Path $dir -Recurse -Filter *.md -File) }
}
$docFiles += @(Get-Item (Join-Path $root 'README.md'))
$docFiles = $docFiles | Where-Object { $_.FullName -notlike '*\bin\*' -and $_.FullName -notlike '*\dist\*' } | Sort-Object FullName -Unique

# 1) 过期路径（只查 lab-orchestrator/ 这个重构前的目录名；
#    F:\<WORKSPACE>\zju-ssh-helper 是本机正确路径，不算过期）
$stale = 0
foreach ($f in $docFiles) {
    $text = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8
    if ($text -match 'lab-orchestrator[\\/]') { Bad ($f.Name + ': 含过期路径 lab-orchestrator/'); $stale++ }
}
if ($stale -eq 0) { Ok '无过期路径' }

# 2) 文档引用的 deploy/ windows/ 脚本必须存在
$missing = 0
foreach ($f in $docFiles) {
    $text = Get-Content -LiteralPath $f.FullName -Raw
    foreach ($m in [regex]::Matches($text, '(?:lab/)?(deploy|windows)/[A-Za-z0-9_.\-]+\.(?:sh|ps1)')) {
        $rel = $m.Value
        if ($rel.StartsWith('lab/')) { $candidate = Join-Path $root $rel } else { $candidate = Join-Path $root ("lab/" + $rel) }
        if (-not (Test-Path $candidate)) { Bad ($f.Name + ': 引用了不存在的脚本 ' + $rel); $missing++ }
    }
}
if ($missing -eq 0) { Ok '引用的部署脚本都存在' }

# 3) 版本号：以代码为唯一来源
$clientVer = ([regex]::Match((Get-Content -LiteralPath (Join-Path $root 'client/zju-common.psm1') -Raw -Encoding UTF8),
    "\`$script:ToolVersion\s*=\s*'([^']+)'")).Groups[1].Value
$labdVer = ([regex]::Match((Get-Content -LiteralPath (Join-Path $root 'lab/labd/__init__.py') -Raw -Encoding UTF8),
    '__version__\s*=\s*"([^"]+)"')).Groups[1].Value
$mcpVer = ([regex]::Match((Get-Content -LiteralPath (Join-Path $root 'lab/lab-mcp/lab_mcp.py') -Raw -Encoding UTF8),
    'SERVER_INFO\s*=\s*\{[^}]*"version":\s*"([^"]+)"')).Groups[1].Value
if (-not ($clientVer -and $labdVer -and $mcpVer)) { Bad '取不到版本号（源码格式变了？）' }

$readme = Get-Content -LiteralPath (Join-Path $root 'README.md') -Raw -Encoding UTF8
if ($readme -notmatch [regex]::Escape('客户端版本 v' + $clientVer)) { Bad ('README: 未声明当前客户端版本 v' + $clientVer) }
if ($readme -notmatch [regex]::Escape('labd ' + $labdVer)) { Bad ('README: 未声明 labd ' + $labdVer) }
if ($readme -notmatch [regex]::Escape('lab-mcp ' + $mcpVer)) { Bad ('README: 未声明 lab-mcp ' + $mcpVer) }

# 已知的过期版本字面量：出现即说明示例没跟着版本走。
# docs/ops/ 是带日期的运维记录，历史版本号属于事实，不做改写。
foreach ($f in $docFiles) {
    if ($f.FullName -like '*\docs\ops\*') { continue }
    $text = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8
    if ($text -match 'v1\.3\.0') { Bad ($f.Name + ': 仍含过期示例 v1.3.0') }
}
Ok ('版本: client ' + $clientVer + ' / labd ' + $labdVer + ' / lab-mcp ' + $mcpVer)

# 4) 所有 MCP 配置 JSON 块必须能解析
$badJson = 0
foreach ($f in $docFiles) {
    if ($f.Extension -ne '.md') { continue }
    $text = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8
    foreach ($block in [regex]::Matches($text, '(?s)```json\s*(.*?)```')) {
        $body = $block.Groups[1].Value.Trim()
        if ($body -notmatch '"mcpServers"') { continue }
        try { $null = $body | ConvertFrom-Json } catch { Bad ($f.Name + ': MCP JSON 块无法解析'); $badJson++ }
    }
}
if ($badJson -eq 0) { Ok 'MCP JSON 块均可解析' }

Write-Host ''
Write-Host ("=== doc-lint: {0} 项失败 ===" -f $fail)
exit $fail

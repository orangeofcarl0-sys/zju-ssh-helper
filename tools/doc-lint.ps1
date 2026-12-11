# doc-lint.ps1 — 文档与代码的一致性门
#
# 为什么需要：文档已经出现过"三套版本号、七个过期路径、引用不存在的脚本"，
# 而组员接入只靠文档。这里只查机器能判定的五类事实，不做文风检查。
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
foreach ($p in @('docs', 'lab', 'lab-mcp', 'client', 'group.example')) {
    $dir = Join-Path $root $p
    if (Test-Path $dir) { $docFiles += @(Get-ChildItem -Path $dir -Recurse -Filter *.md -File) }
}
$docFiles += @(Get-Item (Join-Path $root 'README.md'))
$docFiles = $docFiles | Where-Object { $_.FullName -notlike '*\bin\*' -and $_.FullName -notlike '*\dist\*' -and $_.FullName -notlike '*\reports\*' -and $_.FullName -notlike '*\node_modules\*' } | Sort-Object FullName -Unique

# 1) 过期路径（只查 lab-orchestrator/ 这个重构前的目录名；
#    仓库根的绝对路径是本机正确路径，不算过期）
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
$mcpVer = ([regex]::Match((Get-Content -LiteralPath (Join-Path $root 'lab-mcp/lab_mcp.py') -Raw -Encoding UTF8),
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

# 3b) lab-mcp 公开性：配置模板可解析、校验和一致、代码无硬编码隐私
$mcpCfg = Join-Path $root 'lab-mcp/config.example.json'
if (-not (Test-Path -LiteralPath $mcpCfg)) {
    Bad '缺少 lab-mcp/config.example.json'
}
else {
    try { $null = Get-Content -LiteralPath $mcpCfg -Raw -Encoding UTF8 | ConvertFrom-Json; Ok 'lab-mcp/config.example.json 可解析' }
    catch { Bad ('lab-mcp/config.example.json 无法解析: ' + $_.Exception.Message) }
}

$mcpTool = Join-Path $root 'lab-mcp/lab_mcp.py'
$mcpSums = Join-Path $root 'lab-mcp/SHA256SUMS.txt'
if ((Test-Path -LiteralPath $mcpTool) -and (Test-Path -LiteralPath $mcpSums)) {
    $h = (Get-FileHash -LiteralPath $mcpTool -Algorithm SHA256).Hash.ToLowerInvariant()
    $want = "$h  lab_mcp.py"
    if (((Get-Content -LiteralPath $mcpSums -Raw).Trim()) -ne $want) {
        Bad 'lab-mcp/SHA256SUMS.txt 与 lab_mcp.py 不一致（跑 tools/build-lab-mcp.ps1 -UpdateChecksums）'
    }
    else { Ok 'lab-mcp 校验和一致' }
}
else { Bad '缺少 lab-mcp/lab_mcp.py 或 SHA256SUMS.txt' }

$mcpText = Get-Content -LiteralPath $mcpTool -Raw -Encoding UTF8
if ($mcpText -match '(?<!\d)10\.\d{1,3}\.\d{1,3}\.\d{1,3}(?!\d)') {
    Bad 'lab-mcp/lab_mcp.py 含硬编码私网地址，应只从环境变量读取'
}
else { Ok 'lab-mcp 代码无硬编码隐私' }

# 3c) group/ 必须被 gitignore（私有配置不能入库）
& git -C $root check-ignore -q --no-index group/config.local.json
if ($LASTEXITCODE -eq 0) { Ok 'group/ 已被 gitignore' }
else { Bad 'group/ 未被 gitignore：真实 host/port 会入库' }

# 3d) 当前文档不再引用已移动/删除的路径（历史 docs/ops 除外）
$staleRefs = 0
foreach ($f in $docFiles) {
    if ($f.FullName -like '*\docs\ops\*') { continue }
    $t = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8
    if ($t -match 'lab/lab-mcp') { Bad ($f.Name + ': 仍引用已移动的 lab/lab-mcp'); $staleRefs++ }
    if ($t -match 'tools/sync-public\.ps1') { Bad ($f.Name + ': 仍引用已删除的 tools/sync-public.ps1'); $staleRefs++ }
}
if ($staleRefs -eq 0) { Ok '无已移动/删除路径引用' }

# 3e) Markdown 相对链接必须指向仓库内存在的文件（只查文件部分，不校验锚点）。
#     公开仓库里不允许链到 group/（私有 clone），所以这里不做例外。
$badLinks = 0
foreach ($f in $docFiles) {
    $text = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8
    foreach ($m in [regex]::Matches($text, '\]\(([^)]+)\)')) {
        $raw = $m.Groups[1].Value.Trim()
        if ($raw -match '^(?:https?:|mailto:|#)') { continue }
        # 去掉可选的 title（"..."）和锚点
        $target = ($raw -split '\s+"')[0]
        $target = ($target -split '#')[0].Trim()
        if (-not $target -or $target -match '^<.*>$') { continue }
        $target = $target -replace '\\', '/'
        $candidate = Join-Path $f.DirectoryName $target
        if (-not (Test-Path -LiteralPath $candidate)) {
            Bad ($f.Name + ': 相对链接不存在 ' + $target)
            $badLinks++
        }
    }
}
if ($badLinks -eq 0) { Ok 'Markdown 相对链接均可解析' }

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

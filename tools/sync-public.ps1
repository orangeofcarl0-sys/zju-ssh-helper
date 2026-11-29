# sync-public.ps1 — 把 client/ 同步到公开镜像仓库（orangeofcarl0-sys/zju-ssh）
#
# 这是唯一允许把内容送出本仓库的通道。默认只做「演练」：克隆、覆盖、显示差异，
# 不提交不推送。确认无误后加 -Push 才真正推送。
#
# 用法:
#   powershell -NoProfile -File tools\sync-public.ps1
#   powershell -NoProfile -File tools\sync-public.ps1 -Push
#
# 规则: 只同步 client/ 下的内容；lab/、docs/ 永远不进入公开镜像。

param(
    [string]$PublicRepo = 'https://github.com/orangeofcarl0-sys/zju-ssh.git',
    [string]$Message,
    [switch]$Push
)

$ErrorActionPreference = 'Stop'
$root   = Split-Path -Parent $PSScriptRoot
$client = Join-Path $root 'client'

if (-not (Test-Path $client)) { throw "找不到 client/：$client" }

# 1) 本地工作树必须是干净的，否则推出去的内容和门禁结果对不上
$dirty = & git -C $root status --porcelain
if ($dirty) {
    Write-Host '[warn] 工作树不干净，以下改动不会被本次同步反映：' -ForegroundColor Yellow
    $dirty | ForEach-Object { Write-Host "       $_" -ForegroundColor DarkYellow }
    Write-Host ''
}

# 2) 先跑发布门（拒绝把红的内容推出去）
Write-Host '== 发布门 ==' -ForegroundColor Cyan
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $client 'release\release-gate.ps1') -SkipSmoke
if ($LASTEXITCODE -ne 0) {
    Write-Host '发布门未通过，终止同步。' -ForegroundColor Red
    exit 1
}

# 3) 克隆镜像到临时目录
$tmp = Join-Path $env:TEMP ('zju-ssh-public-' + [guid]::NewGuid().ToString('N'))
Write-Host "== 克隆镜像到 $tmp ==" -ForegroundColor Cyan
& git clone --depth 1 $PublicRepo $tmp
if ($LASTEXITCODE -ne 0) { throw 'clone 失败' }

# 4) 清掉镜像里除 .github 以外的跟踪文件（.github 保持镜像自己的 CI）
Push-Location $tmp
try {
    $tracked = & git ls-files
    foreach ($f in $tracked) {
        # 保留镜像自身：CI 工作流 + 仓库级 .gitignore/.gitattributes
        # （monorepo 的 .gitignore 是按 client/ 布局写的，不能覆盖镜像的）
        if ($f -like '.github/*') { continue }
        if ($f -eq '.gitignore' -or $f -eq '.gitattributes') { continue }
        if (Test-Path $f) { Remove-Item $f -Force }
    }
    # 顺便清掉空目录
    Get-ChildItem -Directory -Recurse | Sort-Object { $_.FullName.Length } -Descending | ForEach-Object {
        if (-not (Get-ChildItem $_.FullName -Force)) { Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue }
    }

    # 5) 覆盖 client/ 内容（排除产物与缓存）
    $excludeDirs = @('bin', 'dist', 'Microsoft')
    & robocopy $client $tmp /E /XD @excludeDirs /XF '*.log' /NFL /NDL /NJH /NJS | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy 失败（$LASTEXITCODE）" }

    # 6) 安全闸：任何 lab/ docs/ 路径出现即中止
    & git add -A
    $staged = & git -C $tmp status --porcelain
    $leak = $staged | Where-Object { $_ -match '^\?\?\s+(lab|docs)/|\s(lab|docs)/' }
    if ($leak) {
        Write-Host '检测到不该外发的路径，已中止：' -ForegroundColor Red
        $leak | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
        exit 1
    }

    Write-Host ''
    Write-Host '== 待推送的差异（前 40 行）==' -ForegroundColor Cyan
    & git -C $tmp status --short | Select-Object -First 40

    if (-not $Push) {
        Write-Host ''
        Write-Host "演练结束。确认无误后重跑并加 -Push（临时目录保留在 $tmp 供检查）。" -ForegroundColor Yellow
        exit 0
    }

    if (-not $Message) { $Message = 'sync: client/ from monorepo ' + (Get-Date -Format 'yyyy-MM-dd') }
    & git -C $tmp commit -m $Message
    & git -C $tmp push origin HEAD
    if ($LASTEXITCODE -ne 0) { throw 'push 失败' }
    Write-Host '已推送。' -ForegroundColor Green
}
finally {
    Pop-Location
    if ($Push) { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
}

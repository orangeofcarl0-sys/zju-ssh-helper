# install-hooks.ps1 — 启用仓库自带的 Git hooks（推送门禁）
#
# 为什么需要手动跑一次：Git 不允许把 .git/hooks 纳入版本控制；
# 用 core.hooksPath 指向仓库内的 .githooks/ 才能让 hook 跟着提交走，
# 但 core.hooksPath 本身是本地配置，每个 clone 要执行一次。
#
# 用法: powershell -File tools\install-hooks.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$hook = Join-Path $root '.githooks\pre-push'
if (-not (Test-Path $hook)) { throw "缺少 $hook" }

& git -C $root config core.hooksPath .githooks
if ($LASTEXITCODE -ne 0) { throw 'git config core.hooksPath 失败' }

$set = (& git -C $root config --get core.hooksPath).Trim()
Write-Host ("[i] core.hooksPath = " + $set)
Write-Host '[i] pre-push 会拒绝推送到公开镜像（zju-ssh）；公开镜像只能走 tools/sync-public.ps1 -Push'

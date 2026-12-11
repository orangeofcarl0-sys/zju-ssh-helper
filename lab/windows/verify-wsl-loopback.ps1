# verify-wsl-loopback.ps1 — 检查 WSL→Windows 的 127.0.0.1 是否可达。
#
# 用法（管理员）：
#   .\lab\windows\verify-wsl-loopback.ps1 -Port 8765
#
# mirrored 模式下 WSL 与 Windows 共享 loopback；NAT 模式下该测试会失败，
# 这正是 `ssh -L 8765:127.0.0.1:8765 lab` 连不上 Windows UI 的原因。
param(
    [int]$Port = 8765,
    [string]$WslDistro = ""
)

$ErrorActionPreference = "Stop"

$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
$listener.Start()
try {
    $probe = @"
import socket, sys
s = socket.socket()
s.settimeout(5)
try:
    s.connect(('127.0.0.1', $Port))
    print('LOOPBACK_OK')
except Exception as exc:
    print('LOOPBACK_FAIL: %s' % exc)
    sys.exit(1)
finally:
    s.close()
"@
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($probe))
    $wslArgs = @()
    if ($WslDistro) { $wslArgs += @("-d", $WslDistro) }
    $wslArgs += @("-e", "python3", "-c", "import base64;exec(base64.b64decode('$encoded').decode())")
    $output = & wsl.exe @wslArgs 2>&1 | Out-String
    $output = $output.Trim()
    Write-Host $output
    if ($LASTEXITCODE -ne 0 -or $output -notmatch "LOOPBACK_OK") {
        Write-Host "[i] Windows 127.0.0.1:$Port 对 WSL 不可达。"
        Write-Host "    NAT 模式下这是预期行为；切 mirrored 后复测，"
        Write-Host "    或把宿主放到 WSL（见 labops/agent/UI-RESEARCH.md §9.1）。"
        exit 1
    }
    Write-Host "[i] Windows 127.0.0.1:$Port 对 WSL 可达；SSH -L 隧道可用。"
    exit 0
}
finally {
    $listener.Stop()
}

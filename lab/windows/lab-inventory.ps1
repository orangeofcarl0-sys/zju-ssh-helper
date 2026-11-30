# lab-inventory.ps1 — P0 只读盘点（Windows 侧）
#
# 以当前用户运行；非管理员会拿到部分 "denied"，属预期。
# 不修改任何系统配置；只在 $env:TEMP 下新建报告目录。
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File windows\lab-inventory.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File windows\lab-inventory.ps1 -Out D:\tmp\lab-report
param(
    [string]$Out = "",
    # Shared data root as seen by Windows; override with -DataRoot.
    [string]$DataRoot = "D:\lab-data"
)

$ErrorActionPreference = "Continue"
$ts = Get-Date -Format "yyyyMMdd-HHmmss"
if (-not $Out) { $Out = Join-Path $env:TEMP ("lab-inventory-" + $ts) }
New-Item -ItemType Directory -Force -Path $Out | Out-Null

function Try-Capture([scriptblock]$Block) {
    try { & $Block 2>&1 | Out-String }
    catch { "ERROR: " + $_.Exception.Message }
}

function Try-Value([scriptblock]$Block) {
    try { & $Block } catch { $null }
}

$facts = [ordered]@{}
$facts.time = (Get-Date).ToString("o")
$facts.computer = $env:COMPUTERNAME
$facts.user = "$env:USERDOMAIN\$env:USERNAME"
$facts.is_admin = (Try-Value {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    (New-Object Security.Principal.WindowsPrincipal($id)).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
})
$facts.ps_version = $PSVersionTable.PSVersion.ToString()
$facts.os = Try-Value { Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber }
$facts.computer_system = Try-Value { Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer, Model, TotalPhysicalMemory }
$facts.cpu = Try-Value { Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors }

# SSH 客户端（Windows->WSL 拉取的前提）
$facts.ssh = [ordered]@{
    where = Try-Capture { where.exe ssh }
    windows_binary = Try-Capture { if (Test-Path "$env:WINDIR\System32\OpenSSH\ssh.exe") { & "$env:WINDIR\System32\OpenSSH\ssh.exe" -V } else { "NOT FOUND" } }
}

# GPU
$facts.gpu = Try-Capture { & nvidia-smi.exe --query-gpu=name,memory.total,driver_version --format=csv,noheader }

# 计划任务（/v 通常需要管理员；被拒是预期）
$facts.task_jobworker = Try-Capture { & schtasks.exe /query /tn LAB-JobWorker /v /fo LIST }
$facts.tasks_lab = Try-Capture { Get-ScheduledTask -TaskName "LAB-*" | Select-Object TaskName, State }

# ACL（只读）
$facts.acl_tools = Try-Capture { & icacls.exe (Join-Path $DataRoot "Public\Tools") }
$facts.acl_spool = Try-Capture { & icacls.exe (Join-Path $DataRoot "Public\Scratch\jobs") }

# Docker
$facts.docker_version = Try-Capture { & docker.exe --version }
$facts.docker_df = Try-Capture { & docker.exe system df }

# 目录存在性与大小
$facts.paths = [ordered]@{}
foreach ($p in @("D:\Lab", "C:\ProgramData\lab", "D:\ProgramData\docker-desktop-data",
                 (Join-Path $DataRoot "Public\Scratch\jobs"),
                 (Join-Path $DataRoot "Public\Tools"))) {
    $facts.paths[$p] = [ordered]@{
        exists = (Test-Path -LiteralPath $p)
        size = Try-Capture {
            if (Test-Path -LiteralPath $p) {
                $item = Get-Item -LiteralPath $p -Force
                if ($item.PSIsContainer) {
                    $sum = (Get-ChildItem -LiteralPath $p -Recurse -Force -File -ErrorAction SilentlyContinue |
                            Measure-Object -Property Length -Sum).Sum
                    "{0:N2} GB" -f ($sum / 1GB)
                } else {
                    "{0:N2} GB" -f ($item.Length / 1GB)
                }
            } else { "-" }
        }
    }
}

# 用户/组（可能被拒）
$facts.local_users = Try-Capture { Get-LocalUser | Select-Object Name, Enabled, Description }
$facts.local_admins = Try-Capture { Get-LocalGroupMember -Group "Administrators" | Select-Object Name, ObjectClass }

# 输出
$jsonPath = Join-Path $Out "facts.json"
$facts | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $jsonPath -Encoding UTF8

$summaryPath = Join-Path $Out "summary.txt"
@(
    "lab-inventory $ts",
    "computer: $($facts.computer)",
    "user: $($facts.user)  admin=$($facts.is_admin)",
    "powershell: $($facts.ps_version)",
    "",
    "== ssh ==",
    $facts.ssh.where,
    $facts.ssh.windows_binary,
    "",
    "== gpu ==",
    $facts.gpu,
    "",
    "== docker ==",
    $facts.docker_version,
    $facts.docker_df,
    "",
    "== task ==",
    $facts.task_jobworker,
    "",
    "== acl tools ==",
    $facts.acl_tools,
    "",
    "== acl spool ==",
    $facts.acl_spool,
    "",
    "== paths ==",
    ($facts.paths.GetEnumerator() | ForEach-Object { "{0} -> exists={1} size={2}" -f $_.Key, $_.Value.exists, $_.Value.size })
) | Set-Content -LiteralPath $summaryPath -Encoding UTF8

Write-Output "out: $Out"
Write-Output "json: $jsonPath"
Write-Output "summary: $summaryPath"

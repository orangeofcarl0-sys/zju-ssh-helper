# lab/ — 工作站编排层

> 本目录是 `zju-ssh-helper` monorepo 的子树。下面所有命令都假设 **`cd lab`**，
> 否则 `bin/labd`、`deploy/install-wsl.sh` 这类相对路径会找不到。

课题组工作站的轻量编排层。设计文档见
[`../docs/ops/LAB-ORCHESTRATION-PLAN.md`](../docs/ops/LAB-ORCHESTRATION-PLAN.md)（内部文档，不入公开库）。

定位：

- `/mnt/d/lab-data` 是唯一主工作区；软性管理，不迁移、不做硬隔离。
- `labd`（WSL，root）负责队列、策略、事件、审计、清道夫。
- `lab-exec`（Windows，非管理员 `labrunner`）通过 SSH 主动向 `labd` 拉取作业，用 Job Object 执行。
- `lab-mcp`（用户本机）负责本地资源探测、放置决策和 MCP 工具面。

当前阶段：**P1 已上线（2026-11-14）**，2026-11 加固：重启对账、输出分块、保留策略、
执行器代码只读、安装器参数化。详细状态与实测结论见 [`../docs/P1-STATUS.md`](../docs/P1-STATUS.md)。

身份、密钥与兜底管理员的正式协定见
[`../docs/MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](../docs/MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)
（私钥不进 MCP、管理员凭据不进 MCP、enrollment/轮换/破窗流程）。

组员如何配置/使用 MCP、管理员如何发放与回收，见
[`../docs/MCP-MEMBER-GUIDE.md`](../docs/MCP-MEMBER-GUIDE.md)
（五步配置、四个工具、故障排查、给 agent 的提示词模板、群公告模板）。
**第一次配置请直接看带截图的逐步手册**
[`../docs/MCP-ONBOARDING-MANUAL.md`](../docs/MCP-ONBOARDING-MANUAL.md)；
想让 agent 代劳，就把
[`../docs/ONBOARDING-PROMPT.md`](../docs/ONBOARDING-PROMPT.md) 里的 prompt 粘给它；
要一页速览用
[`../docs/MCP-QUICKSTART.md`](../docs/MCP-QUICKSTART.md)。

## 架构

```
用户机器                         工作站
ZCode/Claude/Codex/DeepSeek       Windows
  └ lab-mcp ── ssh ─────────────►  lab-exec (labrunner, 非管理员)
       (Python stdlib)              └ Job Object → MATLAB/Python
                                  WSL (systemd)
                                    labd (root, SQLite, Unix socket)
                                    ├ labd-client (每用户)
                                    ├ labd-exec-tcp (labexec, /run/labd-exec/exec.sock)
                                    └ lab-guard (P2)
```

关键点：

- Windows 执行器用 `ssh -N -L <每次连接新选的空闲端口>:/run/labd-exec/exec.sock` 建 **SSH streamlocal**
  隧道，本地 `TcpClient` 连该端口，再进 labd 的 Unix socket。
  - **端口不是固定的**：`LocalPort = 0` 时由 `Get-FreePort` 现选（历史上出现过 17867/17869 两种说法，都不是运行值）。
  - **不走 stdin/stdout**：Windows OpenSSH 9.5p2 不会实时转发重定向 stdin。
  - **不让 labd-exec-tcp 监听 127.0.0.1 TCP**：WSL 的 `wslrelay.exe` 会把它暴露到
    Windows 并占用本地端口，既冲突又绕过 SSH 认证；Unix socket 只对 SSH 隧道可见。
- labd 用 `SO_PEERCRED` 取 uid；MCP 用用户自己的 SSH key，没有额外 token/端口。
- 作业是 typed job（`matlab/python/container/shell`），普通用户不能提交任意命令。
- **MATLAB 例外**：MATLAB 的在线/命名用户许可证绑定 Windows 账户 `a`，在
  `labrunner` 下会无输出挂起。`labctl run matlab` 自动转发到旧 `LAB-JobWorker`
  （以 `a` 运行）；Python/其他作业走 labd + labrunner。可通过
  `LAB_MATLAB_BACKEND=labd` 覆盖（仅限已解决许可证时）。

## P1 快速验证

WSL（先装到临时目录或 `/opt/lab`）：

```bash
sudo -n python3 bin/labd --db /tmp/labd-test.db --socket /tmp/labd.sock --log-dir /tmp/labd-logs
# 另一个终端：
python3 bin/labd-client --call hello '{}'
python3 bin/labd-client --call submit '{"kind":"python","argv":["D:/ProgramData/anaconda3/python.exe","-c","print(12345)"],"cwd":"D:/lab-data/<LAB_USER>","class":"cpu","timeout_sec":30,"resources":{"cpu_slots":2,"mem_mb":1024,"gpu":0}}'
python3 bin/labd-client --call job.list '{"limit":5}'
```

Windows 执行器（测试时可用任意有权限账户；生产用 `labrunner`）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\lab-exec.ps1 -SelfTest -LabHome C:\path\to\lab-home
powershell -NoProfile -ExecutionPolicy Bypass -File windows\lab-exec.ps1 -Once -LabHome C:\path\to\lab-home
```

生产安装：

```powershell
# 管理员；install-labexec.ps1 会调用同目录的 grant-batch-logon.ps1
# （授予 labrunner SeBatchLogonRight，否则 LAB-Executor 不会真正启动）
# 先在 Windows 生成 key，再装 WSL 侧，最后 Start
powershell -NoProfile -ExecutionPolicy Bypass -File windows\install-labexec.ps1
# 把打印出的 labrunner 公钥传回 WSL
sudo -n bash deploy/install-wsl.sh --labexec-pubkey /path/to/labrunner.pub
# 确认 WSL 侧 labd/labd-exec-tcp 正常后
Start-ScheduledTask -TaskName LAB-Executor
```

安装脚本还处理了：`labrunner` 的“密码必需”标志、`Users` 组、private key
属主/ACL（OpenSSH 拒绝非属主可读）、`StopOnIdleEnd=false`。如果漏掉
`grant-batch-logon.ps1`，任务会显示 Ready 但永远不会执行。

MCP 注册（ZCode `~/.zcode/cli/config.json`）：

```json
{
  "mcp": {
    "servers": {
      "lab": {
        "command": "py",
        "args": ["-3", "F:\\<WORKSPACE>\\zju-ssh-helper\\lab\\lab-mcp\\lab_mcp.py"],
        "env": {
          "LAB_HOST": "192.0.2.10",
          "LAB_PORT": "2222",
          "LAB_USER": "<LAB_USER>",
          "LAB_KEY": "C:\\Users\\<LAB_USER>\\.ssh\\lab_ed25519",
          "LAB_REMOTE_CLIENT": "/opt/lab/bin/labd-client"
        }
      }
    }
  }
}
```

Claude Code 用 `.mcp.json` 的 `mcpServers.lab`，Codex 用 `config.toml` 的
`[mcp_servers.lab]`；命令/参数同上。

## P0 用法

在 WSL 上以 root 运行只读盘点：

```bash
sudo -n bash bin/lab-inventory
```

报告：

- 敏感明细：`/var/lib/lab/reports/<timestamp>/`（root 0700）
- 脱敏摘要：`/mnt/d/lab-data/Public/Scratch/reports/<timestamp>/summary.md`

Windows 侧（非管理员可运行，管理员项会标注 denied）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows/lab-inventory.ps1
```

## 仓库约定

- 不提交任何私钥、密码、真实凭据；`deploy/keys/` 只放公钥与说明。
- 不在 `Public/Tools` 放可执行源码；部署到 `/opt/lab`（WSL）与 `C:\ProgramData\lab`（Windows）。
- **PowerShell 脚本必须保存为 UTF-8 with BOM**。PS 5.1 会把无 BOM 的 UTF-8 当 ANSI 读，
  中文会变乱码并破坏引号解析（实测 `install-labexec.ps1` 因此语法失败）。
- 每个阶段结束有验收门；未过不进入下一阶段。

# 工作站 MCP 快速配置卡

> **受众**：第一次配置的组员。
> **目标**：30 分钟内让 agent 调通 `lab_workstation`，并跑完一个 `print(12345)`。
> **完整步骤**：[`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md)；
> **字段/排错**：[`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)。
>
> **最后核对**：2026-12-02（`lab-mcp 0.6.1` / `labd 0.1.0`）。

## 0. 先确认

- [ ] 你有**个人** Linux 账户（不是共享账户，不是管理员账户）。
- [ ] 你的机器能访问 `<LAB_HOST>:2222`（校内/VPN）。
- [ ] Windows 有 `ssh.exe`：`ssh -V`。
- [ ] 有 Python 3.9+：`py -3 --version`。
- [ ] 二选一：拿到管理员发的 `group-<ver>.zip`，或从 GitHub Releases 下载了完整包 /
  `lab-mcp-0.6.1.zip`。
- [ ] 解压后 `lab-mcp/` 与 `group/config.local.json` **平级**（group zip 已内置；
  公开包把管理员另发的 config 放进 `group/`）。

## 1. 四步

### ① 生成专用 key（只做一次）

```powershell
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
```

口令**直接回车留空**。只把 `lab_ed25519.pub` 发给管理员，并用另一个渠道核对
`SHA256:` 前 8 位。

### ② 预置 known_hosts

先核对指纹（问管理员），确认后：

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o StrictHostKeyChecking=accept-new `
    <LAB_USER>@<LAB_HOST> "echo HOSTKEY_OK"
```

### ③ 先测裸 SSH 和 labd

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "echo LAB_OK; id"

ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "/opt/lab/bin/labd-client --call hello '{}'"
```

期望：`LAB_OK` + 你的 uid；`hello` 返回 `"ok": true`。**这两步不过，不要配 MCP。**

### ④ 安装并接入客户端

先确认布局——`group/` 必须和 `lab-mcp/` 平级：

```text
<解压目录>\
├─ lab-mcp\
└─ group\config.local.json
```

```powershell
cd <解压目录>\lab-mcp
.\install.ps1 -User <LAB_USER>
```

macOS / Linux：

```bash
cd <解压目录>/lab-mcp
bash install.sh --user <LAB_USER>
```

安装器读取 `../group/config.local.json`、校验 `SHA256SUMS.txt`，生成 `mcp-config.json`，
并在 `~/.ssh/config` 写一个 `Host lab` 块（`-SshHost` 改名，`-NoSshConfig` 跳过）。
配置里有 `workspace_root` 时会派生 `LAB_WORKSPACE`（个人工作区），`lab_job` 省略
`cwd` 时默认用它。先确认版本：

```powershell
py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" --version
# {"name": "lab-mcp", "version": "0.6.1"}
```

再把其中的 `mcpServers` 合并进客户端配置，重启客户端。

- Codex：`%USERPROFILE%\.codex\config.toml` → `[mcp_servers.lab]`
- ZCode：`%USERPROFILE%\.zcode\cli\config.json` → `mcp.servers.lab`
- Claude Code：项目根 `.mcp.json` → `mcpServers.lab`

## 2. 本地自测（可选但强烈建议）

```powershell
$env:LAB_HOST='<LAB_HOST>'; $env:LAB_PORT='2222'; $env:LAB_USER='<LAB_USER>'
$env:LAB_KEY="$env:USERPROFILE\.ssh\lab_ed25519"
$env:LAB_REMOTE_CLIENT='/opt/lab/bin/labd-client'
$env:LAB_WORKSPACE='<DATA_ROOT_WIN>\<LAB_USER>'

'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' |
  py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" |
  ConvertFrom-Json | ForEach-Object { $_.result.tools.name }
```

期望九行：`lab_workstation` / `lab_plan` / `lab_job` / `lab_usage` / `lab_exec` /
`lab_put` / `lab_get` / `lab_ssh` / `lab_shell`（设 `LAB_DISABLE_SSH=1` 时只有前七个）。

> Git Bash 会改写 `LAB_REMOTE_CLIENT`；请用 PowerShell，或加 `MSYS2_ENV_CONV_EXCL='*'`。

## 3. 第一次对话

> 调用 `lab_workstation`，告诉我队列、执行器、GPU 和磁盘余量。

先跑同步冒烟（几秒出结果）：

> 用 `lab_exec` 跑 `print(12345)`，把退出码和输出原文报给我。

成功标志：`state=done`、`exit_code=0`、`output` 含 `12345`。

再试交互会话：

> 用 `lab_shell` 开一个会话，发送 `echo shell-ok`，读输出，然后关闭。

成功标志：`read` 的文本里有 `shell-ok`，`close` 返回 `closed: true`。

再跑一条 Windows 命令：

> 用 `lab_exec` 的 `win_argv` 跑 `["cmd.exe","/c","ver"]`，报退出码和输出。

成功标志：`state=done`、`exit_code=0`、输出含 Windows 版本。

再跑队列作业：

> 用 `lab_job` 提交一个 python 作业：`kind=python`，
> `argv=["<PYTHON_BASE>","-c","print(12345)"]`，
> `cwd="<LAB_WORKSPACE>"`（可省略，默认就是个人工作区），`class=cpu`，`timeout_sec=60`，
> `resources={cpu_slots:1, mem_mb:512, gpu:0}`。
> 拿到 job_id 后用 get 和 logs 跟到结束，报退出码和日志原文。

成功标志：`done`、退出码 0、日志 `12345`。

## 4. 工具集

| 工具 | 用途 | 关键点 |
|---|---|---|
| `lab_workstation` | 队列/执行器/GPU/磁盘 | 提交前先看；`workers=[]` 说明执行器没连上 |
| `lab_plan` | 本机还是远端 | `placement=remote` 才提交；`local` 就在本机跑 |
| `lab_job` | 提交/查询/日志/取消 | 作业 JSON 用 Windows 路径；设置 `timeout_sec` |
| `lab_exec` | 同步跑短作业（Python/`win_argv`） | 默认 60s；Windows 命令以 labrunner 非管理员运行 |
| `lab_usage` | 用量/磁盘 | `scan=true` 很慢，别频繁扫 |
| `lab_put` / `lab_get` | 工作区小文件（≤8MB） | 直连 SSH；只允许 `LAB_WORKSPACE` 下路径 |
| `lab_ssh` | 原生一次性命令 | **默认开启**；`LAB_DISABLE_SSH=1` 可关 |
| `lab_shell` | tmux 持久会话 | open/send/read/close；适合交互和长任务 |

## 5. 最常见的 5 个错误

| 现象 | 原因 | 处理 |
|---|---|---|
| `Permission denied (publickey)` | 用户/key 路径/公钥未登记 | 核对 `LAB_USER`、`LAB_KEY`；按手册 §3 确认公钥已登记，再重跑 §1③ |
| `Host key verification failed` | 没预置 known_hosts | 回 §1②，先核对指纹 |
| 客户端看不到 `lab` 工具 | 配置语法/路径/没重启 | 跑 §2 本地自测 |
| `策略拒绝：cwd...` | 不在允许的根目录，或用了 WSL 路径 | 改 `<DATA_ROOT_WIN>\<你>\...` |
| 作业立刻 failed | 脚本路径/环境/权限 | `lab_job logs` 看最后 200 行 |

完整 F1–F12：[`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §6。

## 6. 三条红线

1. **私钥不进 MCP 配置、聊天、仓库、共享盘。**
2. **不共用 key；一个设备一把，丢失立即吊销。**
3. **不把密码/token/敏感数据写进 `argv`/`env`/`cwd`。**

另外：MATLAB 用 `labctl run matlab`；不要用共享账户跑个人任务；
MCP 不能 sudo、不能恢复误删；文件只能读写个人工作区内 ≤8MB 的小文件。
`lab_ssh`/`lab_shell` 默认开启，绕过 labd 策略与审计；不需要时设 `LAB_DISABLE_SSH=1`。

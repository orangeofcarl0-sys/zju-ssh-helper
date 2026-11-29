# 工作站 MCP 组员配置与使用指南（v1.0）

> 状态：P1 可用版，2026-11-27。
> 适用：ZCode、Claude Code、Codex、DeepSeek harness，以及任何支持 **stdio MCP** 的客户端。
> 相关文档：[`MCP-QUICKSTART.md`](MCP-QUICKSTART.md)（组员快速配置卡）、
> [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)
> （身份/密钥/兜底管理员协定）、[`P1-STATUS.md`](P1-STATUS.md)（当前实现状态）。
>
> **一句话**：MCP 只是“用你自己的 SSH 身份，把作业交给工作站队列”的本地桥。
> 它不保管私钥，不保管管理员密码，也不替你做管理员操作。

### 阅读路线

| 你是 | 先看这些 | 目的 |
|---|---|---|
| 组员，第一次配置 | §0.1 → §2 → §3 → §4 → §5 → §6.3 示例 A | 30 分钟内跑通第一个作业 |
| 组员，日常使用 | §6 → §7 → §9 | 知道怎么提交、怎么排错 |
| 管理员，开通成员 | §10 → §11 → §12 → §13.2 | 发放、回收、公告 |
| 任何人，出问题 | §9 → §14 | 先自救，再找人 |

---

## 0. 先看这里

### 0.1 三分钟版（可直接发群里）

1. 确认你有工作站 Linux 账户；**不要用 `publicuser` 跑个人任务**。
2. 在本机生成一把**专用** key（只生成一次）：

   ```powershell
   ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
   ```

3. 把 `lab_ed25519.pub` 发给管理员，并用另一个渠道核对指纹前 8 位。
   **私钥（没有 `.pub` 的那个文件）永远不发。**
4. 管理员登记后，先验证裸 SSH：

   ```powershell
   ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <你的Linux用户名>@192.0.2.10 "echo LAB_OK; id"
   ```

5. 把 `lab_mcp.py` 放到本机只你可写的位置，在客户端里填 MCP 配置，重启客户端。
6. 对 agent 说：“调用 `lab_workstation` 看下工作站。”有队列/执行器/磁盘返回就成功。

**三条红线**：

- 私钥不进 MCP 配置、聊天、仓库、共享盘。
- 不共用 key；一个设备一把，丢失立即吊销。
- 不把密码/token/个人敏感数据写进作业的 `argv`、`env` 或 `cwd`。

### 0.2 给组员讲解的 15 分钟脚本

如果由你当面讲，按这个顺序最省时间：

| 时间 | 内容 | 目的 |
|---|---|---|
| 3 min | 画一张图：agent → 本机 `lab-mcp` → SSH → 工作站 `labd` → 队列 → Windows 执行器 | 先建立“它只是桥”的直觉 |
| 3 min | 讲三条红线 + 四个工具（看状态、评估、提交、用量） | 先讲边界，再讲功能 |
| 4 min | 现场演示 `lab_workstation` → `lab_plan` → 提交 `print(123)` → `lab_job logs` | 让他们看到完整闭环 |
| 5 min | 每人现场生成 key、发 `.pub`、填配置、跑一次 `lab_workstation` | 当场排掉 80% 的配置错误 |

讲解时反复强调一句话：

> **MCP 不代表管理员，只代表你自己；它做的每一件事，都等价于你用 SSH 登录后执行。**

组员其实只需要记住三个问题的答案：

1. **我的任务该在哪跑？** → 问 agent 前先 `lab_plan`；`local` 就本机，`remote` 才提交。
2. **怎么提交、怎么看结果？** → `lab_job submit` → `get`/`logs`；失败先看最后 200 行。
3. **出问题找谁？** → 先按 §9 自检；把错误原文/`job_id` 发给管理员，不发私钥。

### 0.3 常见误解（先打预防针）

| 误解 | 实际 |
|---|---|
| “MCP 是远程桌面/远程 IDE” | 不是。它只提交作业、查状态，不提供图形界面。 |
| “MCP 会把我的项目自动同步过去” | 不会。作业只能读工作站上已有的 `D:\lab-data`；本机独有文件它看不到。 |
| “MCP 能帮我 sudo/装软件/改系统” | 不能。MCP 只走 labd 的三个作业/状态工具；`lab_recover` 仍是 P2 占位。 |
| “把 key 发给管理员，让他帮我配更方便” | 不行。私钥离开你的机器就不再是“你的身份”。 |
| “用 `publicuser` 大家都能跑” | 不行。共享账户无法审计到人，且不适用一人一钥。 |
| “MCP 会监控我本机的 rm” | 当前不会。它只检查提交到 `labd` 的作业；本机 agent 动作拦截是 P2 `lab-guard`。 |
| “MCP 是安全沙箱” | 不是。`labd` 策略是防误操作，不是硬隔离；`/mnt/d/lab-data` 是软性管理。 |

---

## 1. MCP 到底是什么

### 1.1 数据流

```text
你的机器（较不可信）                         工作站（较可信）
┌───────────────────────────┐              ┌────────────────────────────────┐
│ ZCode / Claude / Codex    │              │ sshd :2222                     │
│   └─ agent                │              │   ├─ 你的 Linux 账户（labusers）│
│       └─ lab-mcp（本机）  │  你的 SSH key │   └─ labexec（forced command） │
│           └─ ssh.exe ─────┼─────────────►│                                │
│               └─ 私钥/agent│              │ labd（root，Unix socket）      │
│                           │              │   ├─ 队列/调度/策略/审计       │
│ 配置文件只放 key 路径      │              │   └─ labd-exec-tcp             │
└───────────────────────────┘              │        └─ Windows labrunner    │
                                           │             └─ Job Object      │
                                           └────────────────────────────────┘
```

关键点：

- `lab-mcp` 是**每个用户本机**的 stdio 进程，不是共享服务。
- 每次工具调用会起一个 `ssh`，用你的 key 登录，执行
  `/opt/lab/bin/labd-client --call ...`。
- `labd` 用 Unix socket 的 `SO_PEERCRED` 取 uid；**身份由 SSH 登录账户决定**，
  不是 MCP 配置里的字符串决定的。
- 没有额外 token、没有共享端口、没有管理员密码。

### 1.2 四个工具（当前已上线）

| 工具 | 作用 | 典型问题 |
|---|---|---|
| `lab_workstation` | 队列、执行器、GPU、磁盘 | “工作站现在忙吗？” |
| `lab_plan` | 判断本机跑还是远端跑 | “这个任务该在哪跑？” |
| `lab_job` | 提交/查询/日志/取消 | “帮我提交/看看跑到哪了” |
| `lab_usage` | 成员/项目用量与磁盘 | “谁占了多少？还剩多少？” |

> `lab_key`、`lab_recover`、`lab_admin` 是协定里的后续接口，**当前 P1 尚未实现**。
> 现在不要对 agent 说“帮我登记 key/恢复文件”，它做不到。

### 1.3 它不做什么

- 不做文件同步/上传；不把本机项目传到工作站。
- 不做管理员通道；不能 sudo、改系统、重置密码、装驱动。
- 不做密钥分发；MCP 不生成、不接收、不转发私钥。
- 不做本机命令拦截；本机 `rm`、跨目录写目前没有 hook 阻拦（P2）。
- 不做 MATLAB 队列；MATLAB 许可证绑定 Windows 账户 `a`，仍走
  `labctl run matlab`（legacy worker）。
- 不做“反向唤醒 agent”；P2 才规划。

---

## 2. 前置条件

| 条件 | 要求 | 检查 |
|---|---|---|
| 工作站账户 | 个人 Linux 账户，非 `publicuser`、非 `a`、非 `labexec` | 管理员开通 |
| 网络 | 能访问 `192.0.2.10:2222`（校内/VPN） | `Test-NetConnection` |
| SSH 客户端 | Windows 10/11 自带 OpenSSH Client | `ssh -V` |
| Python | 3.9+，仅本机运行 MCP；只用标准库 | `py -3 --version` |
| MCP 文件 | `lab_mcp.py`，放在本机只你可写的位置 | 见 §4.4 |
| 客户端 | 支持 stdio MCP | ZCode/Claude Code/Codex/DeepSeek |

### 2.1 身份矩阵

| 账户 | 用途 | 能否用于个人 MCP |
|---|---|---|
| `<你的用户名>` | 个人作业、个人目录 | **是**，`LAB_USER` 填它 |
| `publicuser` | 共享运维 | 否；不要用于个人任务 |
| `a` | MATLAB 许可证/管理员 | 否；管理员专用 |
| `labexec` | Windows 执行器服务 | 否 |
| `labadmin` | 控制台破窗 | 否；密码不经过 MCP |

---

## 3. 配置前自检（先排除网络/客户端问题）

Windows PowerShell：

```powershell
ssh -V
py -3 --version
Test-Path "$env:USERPROFILE\.ssh"
Test-NetConnection 192.0.2.10 -Port 2222
```

期望：

- `ssh -V` 有版本输出；
- `py -3 --version` 有 `Python 3.x`；
- `Test-NetConnection` 最后一行 `TcpTestSucceeded : True`。

Linux/macOS：

```bash
ssh -V
python3 --version
nc -vz 192.0.2.10 2222
```

如果端口不通：先解决校园网/VPN/防火墙，不要改 MCP 配置。
如果 `ssh` 不存在：Windows 设置 → 应用 → 可选功能 → 添加“OpenSSH 客户端”。

---

## 4. 五步配置

### 4.1 第 1 步：生成专用 key

Windows PowerShell：

```powershell
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
```

Linux/macOS：

```bash
ssh-keygen -t ed25519 -a 100 -f ~/.ssh/lab_ed25519 -C "$(whoami)@$(hostname)"
```

规则：

- **一个设备一把 key**；换设备重新生成，不拷贝私钥。
- 不要复用日常 `id_ed25519`；专用 key 才能单独吊销。
- **passphrase 必须留空**：MCP 固定用 `-i <key> -o BatchMode=yes -o IdentitiesOnly=yes`，
  既不问口令也不读 ssh-agent（见 §4.5）。设了口令的 key 在 MCP 里会稳定失败。
- 私钥必须在你的用户目录；不要放 `D:\lab-data\Public`、共享盘、网盘同步目录。
- `authorized_keys` 里登记的是 `.pub`，公钥不是秘密；私钥才是。

生成后会得到：

```text
~/.ssh/lab_ed25519       ← 私钥，永不外发
~/.ssh/lab_ed25519.pub   ← 公钥，发给管理员
```

### 4.2 第 2 步：登记公钥（enrollment）

先看指纹：

```powershell
ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"
```

输出类似：

```text
256 SHA256:AbCdEfGh... <LAB_USER>@LAPTOP  (ED25519)
```

然后把 **`.pub` 文件**发给管理员，并通过另一个渠道（当面/语音/电话）念
`SHA256:` 后的前 8 位。管理员核对后再写入，防止有人中途替换公钥。

管理员侧的目标写法（`lab-keyctl` 实现后）：

```bash
lab-keyctl add <user> ./<user>-laptop.pub --label laptop
```

**当前 P1 的真实状态**：`lab-keyctl` 和 MCP 的 `lab_key` 尚未实现，
enrollment 由管理员手工/现有脚本完成。你只需要把 `.pub` 交过去，
不要自己改工作站上的 `authorized_keys`，也不要把私钥发给任何人。

登记完成后你会收到：

- Linux 用户名；
- 主机 `192.0.2.10`、端口 `2222`；
- 登记指纹；
- 生效时间/管理员联系方式。

### 4.3 第 3 步：先验证裸 SSH（不要直接上 MCP）

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <你的Linux用户名>@192.0.2.10 "echo LAB_OK; id; hostname"
```

期望：

```text
LAB_OK
uid=1001(<user>) gid=1001(<user>) groups=...
<hostname>
```

再验证 `labd`：

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <你的Linux用户名>@192.0.2.10 "/opt/lab/bin/labd-client --call hello '{}'"
```

期望返回 JSON，含 `"ok": true`、你的 `uid`、`"server": "labd"`。

注意：

- **第一次连接**会问 host key；先向管理员核对指纹，确认后再输入 `yes`。
  MCP 以 `BatchMode=yes` 运行，不会替你确认 host key；所以必须先在终端连一次。
- 如果提示 host key 变更，先找管理员确认，再执行：
  ```powershell
  ssh-keygen -R "[192.0.2.10]:2222"
  ```
- 裸 SSH 不通时，MCP 一定不通；先修 SSH，不要反复改 MCP 配置。

### 4.4 第 4 步：安装 `lab_mcp.py`

标准方式是仓库/组内包里的安装器：

```powershell
cd lab-mcp
.\install.ps1 -User <你的Linux用户名>        # Windows
```
```bash
cd lab-mcp
./install.sh --user <你的Linux用户名>         # macOS / Linux
```

安装器会：

1. 读取私有 `group/config.local.json`（管理员私下给你，或 group zip 已内置）；
2. 用 `SHA256SUMS.txt` 校验 `lab_mcp.py`；
3. 复制到 `%LOCALAPPDATA%\lab-mcp\lab_mcp.py`（macOS/Linux 是
   `${XDG_DATA_HOME:-~/.local/share}/lab-mcp/`）；
4. 生成 `mcp-config.json`，直接提供宿主/端口/用户/密钥路径。

**不要**：

- 从 `D:\lab-data\Public\Tools` 或任何全员可写的共享目录直接运行；
  MCP server 是以你的身份执行的代码，共享可写 = 供应链风险。
- 从聊天窗口复制粘贴来历不明的 `lab_mcp.py`。
- 把它放在网盘自动同步目录（可能把本地路径/日志同步出去）。

`lab_mcp.py` 只用 Python 标准库，不需要 `pip install`。
更新时 `git pull`（或换新 zip）→ 重跑安装器 → **重启客户端**；旧文件会备份成
`.bak-<时间戳>`。

### 4.5 第 5 步：注册到 MCP 客户端

#### 公共环境变量

| 变量 | 必填 | 示例 | 说明 |
|---|---|---|---|
| `LAB_HOST` | 是 | `192.0.2.10` | 工作站地址 |
| `LAB_PORT` | 是 | `2222` | SSH 端口 |
| `LAB_USER` | 是 | `<LAB_USER>` | 你的 Linux 账户；必须与 SSH 登录一致 |
| `LAB_KEY` | 是 | `C:\Users\<LAB_USER>\.ssh\lab_ed25519` | **私钥路径**，不是私钥内容；必须是绝对路径 |
| `LAB_REMOTE_CLIENT` | 否 | `/opt/lab/bin/labd-client` | 默认值即可 |
| `LAB_SSH` | 否 | `C:\Windows\System32\OpenSSH\ssh.exe` | 一般不用；Git Bash 环境才需要 |
| `LAB_SSH_AGENT` | 否 | `\\.\pipe\openssh-ssh-agent` | **未实现**：代码不读此变量，始终 `-i` |

> **`BatchMode=yes` + `IdentitiesOnly=yes` 的含义**：`lab_mcp.py` 每次都传
> `-i <LAB_KEY>`，并且**不读 ssh-agent**。所以：
> - 无口令 key：直接可用。
> - 有口令 key：MCP 无法解锁，一定认证失败——ssh-agent 也帮不上（不在调用链里）。
>
> 结论：**用无口令专用 key**，靠文件 ACL（仅当前用户可读）保护，
> 并接受“文件被复制即可用”的风险；丢失后立即让管理员吊销。不要把私钥放共享盘。

#### ZCode

配置文件：`C:\Users\<你>\.zcode\cli\config.json`

```json
{
  "mcp": {
    "servers": {
      "lab": {
        "command": "py",
        "args": ["-3", "C:\\Users\\<你>\\AppData\\Local\\lab-mcp\\lab_mcp.py"],
        "env": {
          "LAB_HOST": "192.0.2.10",
          "LAB_PORT": "2222",
          "LAB_USER": "<你的Linux用户名>",
          "LAB_KEY": "C:\\Users\\<你>\\.ssh\\lab_ed25519",
          "LAB_REMOTE_CLIENT": "/opt/lab/bin/labd-client"
        }
      }
    }
  }
}
```

说明：

- 已有 `mcp.servers` 时**合并**，不要覆盖整个文件。
- JSON 不允许尾逗号；Windows 路径要双反斜杠。
- 如果 `py` 不在 PATH，把 `command` 改成
  `"C:\\ProgramData\\anaconda3\\python.exe"`，`args` 只留脚本路径。
- 改完重启 ZCode（MCP server 在客户端启动时拉起）。

#### Claude Code

项目根目录 `.mcp.json`（或按 Claude Code 文档放到用户级配置）：

```json
{
  "mcpServers": {
    "lab": {
      "command": "py",
      "args": ["-3", "C:\\Users\\<你>\\AppData\\Local\\lab-mcp\\lab_mcp.py"],
      "env": {
        "LAB_HOST": "192.0.2.10",
        "LAB_PORT": "2222",
        "LAB_USER": "<你的Linux用户名>",
        "LAB_KEY": "C:\\Users\\<你>\\.ssh\\lab_ed25519",
        "LAB_REMOTE_CLIENT": "/opt/lab/bin/labd-client"
      }
    }
  }
}
```

也可以用 `claude mcp add` 添加，环境变量用 `-e KEY=VALUE`；
命令/参数与上面一致。

#### Codex

配置文件：`C:\Users\<你>\.codex\config.toml`

```toml
[mcp_servers.lab]
command = "py"
args = ["-3", 'C:\Users\<你>\AppData\Local\lab-mcp\lab_mcp.py']

[mcp_servers.lab.env]
LAB_HOST = "192.0.2.10"
LAB_PORT = "2222"
LAB_USER = "<你的Linux用户名>"
LAB_KEY = 'C:\Users\<你>\.ssh\lab_ed25519'
LAB_REMOTE_CLIENT = "/opt/lab/bin/labd-client"
```

TOML 里 Windows 路径用**单引号字面量**，避免 `\` 被当转义。
也可以全部用正斜杠（`F:/<WORKSPACE>/...`、`C:/Users/...`），更不容易写错。

**Codex 桌面版图形化添加（实测路径）**：

1. `Ctrl+,` 打开设置 → 搜索 `MCP` → 打开 **MCP 服务器**；
2. 右上角 **添加** → **添加 MCP 服务器**；
3. 填写：
   - 名称：`lab`
   - 类型：`STDIO`
   - 启动命令：`py`（不在 PATH 就填 `C:\Windows\py.exe` 或 Python 绝对路径）
   - 参数：`-3`、`%LOCALAPPDATA%\lab-mcp\lab_mcp.py`（安装器生成）
   - 环境变量：直接粘贴 `mcp-config.json` 里的 `env`（host/port/user/key/remote）
   - 工作目录：`%LOCALAPPDATA%\lab-mcp`
4. **保存**，确认列表里 `lab` 开关为开；
5. 新建对话，问“列出可用 MCP 工具”，应看到 `mcp__lab__lab_workstation`、
   `mcp__lab__lab_plan`、`mcp__lab__lab_job`、`mcp__lab__lab_usage`。

> 图形化添加本质上也是写 `~/.codex/config.toml` 的 `[mcp_servers.lab]`。
> 保存后建议 `Get-Content` 看一眼，确认路径/环境变量没有被转义破坏。

#### DeepSeek harness / 其他 stdio 客户端

按其 MCP 文档添加一个 **stdio** server：

- `command`: `py`（或 Python 绝对路径）
- `args`: `["-3", "<lab_mcp.py 绝对路径>"]`
- `env`: 上表五个变量

当前只支持 stdio，不要配 HTTP/SSE。

---

## 5. 验证：从本地到远端

### 5.1 先测 MCP server 本身（不需要 SSH）

PowerShell：

```powershell
@'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
'@ | py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py"
```

期望看到两行 JSON：`initialize` 结果和四个工具。
如果这里就失败，问题在 Python/脚本路径/JSON 配置，不在 SSH。

### 5.2 再测客户端

重启客户端后：

1. MCP server 列表里出现 `lab`；
2. 工具列表出现 `lab_workstation`、`lab_plan`、`lab_job`、`lab_usage`；
3. 对 agent 说：“调用 `lab_workstation`，告诉我队列、执行器、磁盘。”

期望返回类似：

```json
{
  "states": {"done": 3, "queued": 0, "running": 0},
  "workers": [
    {
      "id": "labrunner@...",
      "host": "...",
      "capacity": {"cpu_slots": 28, "gpu_slots": 1, "max_jobs": 1},
      "used_cpu": 0,
      "used_gpu": 0,
      "current": null,
      "queue": 0
    }
  ],
  "disk": {"total_gb": 1400, "used_gb": 900, "free_gb": 500, "percent": 64.3},
  "queue": 0,
  "running": 0
}
```

如果 `workers` 为空：执行器没连上，先找管理员，不要反复提交作业。

---

## 6. 工具使用手册

### 6.1 `lab_workstation`

无参数。返回：

| 字段 | 含义 |
|---|---|
| `states` | 各状态作业数（queued/running/done/failed/timeout/canceled/lost） |
| `workers` | 执行器列表：容量、已用 CPU/GPU、当前作业、队列、最后心跳 |
| `capacity` | 配置容量（当前 28 CPU slots / 1 GPU / 单执行器 1 个作业） |
| `disk` | `D:\lab-data` 所在盘的总量/已用/剩余/百分比 |
| `queue` / `running` | 排队/运行数 |

使用时机：

- 提交前：确认执行器在线、队列不长、磁盘有空间。
- 作业卡住时：看 `workers[].current` 和 `last_heartbeat`。
- 失败后：确认是执行器掉线还是作业本身失败。

解释：

- `workers=[]`：执行器未连接。
- `last_heartbeat` 很旧（>60s）：调度器会跳过该执行器；作业可能一直排队。
- `used_cpu=28/28` 但 `current=null`：可能是旧账未回收；找管理员。
- `disk.free_gb` 很小：先清理/找管理员，不要提交大输出。

### 6.2 `lab_plan`

输入：

| 字段 | 类型 | 说明 |
|---|---|---|
| `kind` | `python`/`matlab`/`container` | 任务类型；成员实际只提交 `python` |
| `class` | `interactive`/`cpu`/`gpu`/`batch`/`io` | 资源类别 |
| `est_sec` | 整数 | 预估时长（秒） |
| `est_mem_gb` | 数字 | 预估内存（GB） |
| `requires_gpu` | 布尔 | 是否必须 GPU |
| `project_mode` | `local`/`hybrid`/`remote` | 项目整体位置 |
| `force_remote` | 布尔 | 强制远端；只允许用户明确要求时使用 |

当前决策顺序（实现逻辑）：

1. `project_mode=remote` → `remote`；
2. `requires_gpu=true` 且本机探测不到 GPU → `remote`；
3. `est_mem_gb` 存在，且本机可用内存 `< est_mem_gb × 1.4` → `remote`；
4. 本机 CPU 负载 `> 70%` → `remote`（仅 Windows 探针有该字段）；
5. `force_remote=true` → `remote`；
6. 否则 `local`。

注意：

- 本机探针是**瞬时采样**，不是基准测试；大任务请把 `est_mem_gb`/`est_sec` 报真实值。
- `hybrid` 当前不会短路，仍按本机资源判断；只有 `remote` 会直接判远端。
- Windows 本机 GPU 探测依赖 `nvidia-smi` 在 PATH；探测不到会误判“本机无 GPU”。
  `local.gpu` 是 `nvidia-smi` 的原始 CSV 输出，存在即表示探测到 GPU。
- `placement=local` 只表示“建议本机跑”，MCP **不会**自动提交；本机执行由 agent/你决定。
- `force_remote` 不要由 agent 自行设置；只有你明确说“强制远程”才用。

示例：

```json
{
  "kind": "python",
  "class": "cpu",
  "est_sec": 1800,
  "est_mem_gb": 4,
  "requires_gpu": false,
  "project_mode": "local"
}
```

返回：

```json
{
  "decision": {"placement": "remote", "reasons": ["local CPU load 82.0% > 70%"]},
  "local": {"system": "Windows", "cpu_load_pct": 82.0, "mem_avail_gb": 6.2, "disk_free_gb": 120.0},
  "remote": {"queue": {"queued": 0, "ahead_est_sec": 0}, "eta_p50_sec": 1800, "capacity": {"cpu_slots": 28, "gpu_slots": 1, "max_jobs": 1}}
}
```

### 6.3 `lab_job`

#### action 一览

| action | 必填 | 说明 |
|---|---|---|
| `submit` | `job` | 提交作业，返回 `job_id`/队列位置/ETA |
| `list` | 无 | 默认只看自己的作业；`state` 过滤；`limit` ≤ 500 |
| `get` | `job_id` | 作业详情 + 当前 ETA + `exit_code` |
| `logs` | `job_id` | 最后 200 行（stdout+stderr），最多 512KB |
| `cancel` | `job_id` | 取消排队/运行作业，杀进程树 |

#### submit 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `kind` | 是 | `python`；`matlab` 对成员拒绝；`shell` 仅管理员；`container` 未验证 |
| `argv` | 是 | 非空字符串数组；`argv[0]` 必须是允许的解释器 |
| `cwd` | 是 | **Windows 路径**，必须在 `D:\lab-data` 下；跨成员目录会警告 |
| `class` | 否 | 默认 `cpu`；`interactive`/`cpu`/`gpu`/`batch`/`io` |
| `timeout_sec` | 强烈建议 | 1–259200（72h）；不填可能一直跑 |
| `est_sec` | 否 | 用于排队 ETA；不填按类别估算 |
| `resources` | 否 | `{cpu_slots, mem_mb, gpu}`；`cpu_slots` 1–64，`mem_mb>0`，`gpu` 0/1 |
| `env` | 否 | 字符串键值对；**不要放秘密**，会入库/审计 |
| `project_id` | 否 | 项目标识，便于统计 |
| `priority` | 否 | 0–100，默认 0；不是抢占 |
| `idempotency_key` | 否 | 重试去重；只对未结束作业生效 |

返回：

```json
{
  "job_id": "j-20261127-...",
  "state": "queued",
  "warnings": [],
  "queue_position": 1,
  "eta_seconds": 1800
}
```

`warnings` 要展示给用户；例如跨成员 `cwd` 会返回 “cwd 位于其他成员目录”。

#### 示例 A：最小 Python 冒烟

```json
{
  "kind": "python",
  "argv": ["D:\\ProgramData\\anaconda3\\python.exe", "-c", "print(12345)"],
  "cwd": "D:\\lab-data\\<你的用户名>",
  "class": "interactive",
  "timeout_sec": 60,
  "resources": {"cpu_slots": 1, "mem_mb": 512, "gpu": 0}
}
```

#### 示例 B：Conda 环境 + GPU + 幂等

```json
{
  "kind": "python",
  "argv": [
    "C:\\Users\\a\\.conda\\envs\\lstm_env\\python.exe",
    "D:\\lab-data\\<你的用户名>\\proj\\train.py",
    "--epochs", "10"
  ],
  "cwd": "D:\\lab-data\\<你的用户名>\\proj",
  "class": "gpu",
  "timeout_sec": 7200,
  "est_sec": 3600,
  "resources": {"cpu_slots": 8, "mem_mb": 16384, "gpu": 1},
  "env": {"PYTHONUNBUFFERED": "1"},
  "project_id": "proj",
  "idempotency_key": "train-20261127-1"
}
```

Conda 环境注意：

- 执行器以 `labrunner` 运行；只有管理员已授权 ACL 的环境可读。
- 先用 `labctl envs` 看可用解释器；新环境需要管理员加 ACL。
- `D:\ProgramData\anaconda3\python.exe` 是公共 base；`C:\Users\<ADMIN_USER>\.conda\envs\<name>\python.exe`
  是当前已授权的环境路径。

#### 示例 C：长批处理

```json
{
  "kind": "python",
  "argv": ["D:\\ProgramData\\anaconda3\\python.exe", "D:\\lab-data\\<你>\\proj\\batch.py"],
  "cwd": "D:\\lab-data\\<你>\\proj",
  "class": "batch",
  "timeout_sec": 21600,
  "est_sec": 14400,
  "resources": {"cpu_slots": 16, "mem_mb": 32768, "gpu": 0},
  "project_id": "batch-2026-11"
}
```

#### 不支持/不要用的写法

| 写法 | 结果 |
|---|---|
| `kind: "matlab"` | 成员被策略拒绝；用 `labctl run matlab` |
| `kind: "shell"` | 成员被策略拒绝 |
| `kind: "container"` | 策略允许但执行器未验证，暂不使用 |
| `argv[0]` 指向 `cmd.exe`/`bash`/任意 exe | 被策略拒绝（python 必须是允许的解释器） |
| `cwd` 用 `/mnt/d/...` | 执行器在 Windows 上，路径不存在；用 `D:\lab-data\...` |
| `cwd` 指向其他成员目录 | 允许但返回 warning；写入前先征得对方同意 |
| `env` 放 `TOKEN`/`PASSWORD` | 会入库/审计/可能进日志；不要这样做 |

#### 查询/日志/取消

```json
{"action": "get", "job_id": "j-20261127-..."}
```

返回中的 `state`/`exit_code`/`error`/`peak_rss_mb` 是主要判据。

```json
{"action": "logs", "job_id": "j-20261127-..."}
```

只返回最后 200 行；完整日志在 `/var/log/labd/jobs/<id>.log`（管理员可看）。

```json
{"action": "cancel", "job_id": "j-20261127-..."}
```

取消运行中作业会杀整棵进程树；状态变为 `canceled`，容量释放可能有几秒延迟。

轮询建议：

- 每 10–30 秒一次 `get`，不要 tight loop；每次调用都是一次 SSH。
- 长作业优先看 `lab_workstation` 的 `current`，不必频繁 `get`。
- MCP 没有 `wait` action；需要阻塞等待时用 `labd-client --call job.wait`（管理员/终端）。

### 6.4 `lab_usage`

输入：`{"scan": true|false}`。

- `scan=false`（默认）：读最近一次缓存；可能为空。
- `scan=true`：现场扫描，可能很慢（MCP 超时 180s）。

返回成员/项目大小与磁盘。当前**没有硬配额**；大目录/中间文件靠自觉 + 管理员提醒。
定期看一眼，尤其是长期跑实验的人。

---

## 7. 日常使用规范

### 7.1 推荐工作流

```text
1. lab_workstation         ← 执行器在线？队列长吗？磁盘够吗？
2. lab_plan                ← 本机还是远端？
3. placement=local         → 本机跑，不提交
   placement=remote        → 4
4. 把 job spec 给用户确认   ← kind/argv/cwd/class/resources/timeout
5. lab_job submit          ← 拿 job_id
6. lab_job get（10–30s）   ← 看状态/exit_code
7. 失败 → lab_job logs     ← 最后 200 行
8. 完成 → 报告 + 清理中间文件
```

### 7.2 放置策略

| 场景 | 建议 |
|---|---|
| 本机空闲、任务 < 5 分钟 | 本机跑，别占队列 |
| 本机 CPU 忙/内存不够 | 远端，`class=cpu`/`batch` |
| 需要 GPU | 远端，`class=gpu` + `gpu=1`；不要空占 |
| 项目代码/数据都在工作站 | `project_mode=remote` |
| 短交互调试 | 本机；远端队列不适合反复试错 |
| 长批处理 | 远端，`class=batch`，设置真实 `timeout_sec`/`est_sec` |
| 大内存 | 真实填 `est_mem_gb`/`mem_mb`；虚报会 OOM 或影响他人 |

### 7.3 路径与数据

| 用途 | Windows（作业里用） | WSL（终端里用） |
|---|---|---|
| 个人工作区 | `D:\lab-data\<你>` | `/mnt/d/lab-data/<你>` |
| 公共区 | `D:\lab-data\Public` | `/mnt/d/lab-data/Public` |
| Python base | `D:\ProgramData\anaconda3\python.exe` | `/mnt/d/ProgramData/anaconda3/python.exe` |
| Conda envs | `C:\Users\<ADMIN_USER>\.conda\envs\<name>\python.exe` | `/mnt/c/Users/a/.conda/envs/<name>/python.exe` |

规则：

- **作业的 `cwd`/`argv` 用 Windows 路径**，因为执行器在 Windows 上。
  WSL 里可以用 `wslpath -w /mnt/d/...` 转换。
- 只写自己的目录；跨成员目录只读，写入前征得对方同意。
- 不要把数据集复制进 `C:\ProgramData\lab\jobs`；那是执行器内部目录。
- 产物写到项目目录；日志用 `lab_job logs` 取，不要依赖执行器本地文件。
- 当前没有自动回收站；删除是真实的，先备份/确认。
- 磁盘紧张时先清自己的中间文件，再看 `lab_usage`/`lab_workstation`。

### 7.4 安全与隐私

- **不要**把私钥、密码、token 放进 MCP 配置、`argv`、`env`、`project_id` 或聊天。
  作业参数会进 SQLite/审计/日志。
- **不要**把 `.env` 内容直接贴给 agent 让它“帮你填进 env”；用作业所在目录的配置文件，
  并确保文件权限正确。
- MCP 以你的 OS 用户运行，能读你有权限读的本地文件；只给你信任的 agent 开。
- `/mnt/d/lab-data` 是软性管理，其他成员可能读得到；不要放敏感数据。
- `labd` 策略是防误操作，不是安全边界；有 root 的人可以绕过。
- 不要共用 key/配置；不要把 MCP 配置目录共享给其他用户。

### 7.5 Do / Don't

| Do | Don't |
|---|---|
| 先 `lab_workstation` 看执行器 | 不看状态直接提交 |
| 先 `lab_plan` 再决定 | agent 擅自 `force_remote` |
| 设置 `timeout_sec` | 让作业无限跑 |
| 先用小作业冒烟 | 一上来跑 6 小时训练 |
| 失败看 `logs` | 静默重试十次 |
| 用 `idempotency_key` 去重 | 重复提交同一批处理 |
| 写自己的目录 | 跨用户写/删 |
| 完成后清理中间文件 | 把工作站当永久网盘 |
| MATLAB 用 `labctl run matlab` | 通过 MCP 提交 MATLAB |
| 保护私钥 | 把私钥发群里/放共享盘 |
| 用 `publicuser` 做运维 | 用 `publicuser` 跑个人任务 |

### 7.6 典型场景剧本

**场景 1：本机跑个小脚本（< 5 分钟）**

```text
lab_plan → placement=local → 直接在本机跑，不提交。
```

不要为了“试试远端”占队列。

**场景 2：本机内存不够/CPU 忙**

```text
lab_plan(est_mem_gb=16) → placement=remote
→ 展示 job spec 给用户确认 → submit class=batch/cpu
→ 轮询 get → logs → 报告产物路径
```

**场景 3：GPU 训练**

```text
lab_plan(requires_gpu=true, est_mem_gb=12) → remote
→ 用户确认 GPU + 预计时长 + timeout
→ submit class=gpu, resources.gpu=1, timeout_sec=...
→ 不要空占 GPU；失败先看 logs 是否 OOM/环境问题
```

**场景 4：长批处理**

```text
class=batch, est_sec=真实值, timeout_sec=上限+余量,
idempotency_key=<project>-<date>-<run>
→ 低频轮询；不要反复重提
```

**场景 5：需要读别人的数据**

```text
只读：可以，但在报告里说明跨用户路径；
写入/删除：先征得对方同意，再提交；
不要用 agent 批量改别人目录。
```

**场景 6：作业失败**

```text
lab_job get → state/exit_code
lab_job logs → 最后 200 行
判断：路径错/环境错/权限错/代码错
修正后最多重试 2 次；仍失败则报告，不要静默循环。
```

### 7.7 使用协议（建议纳入组规）

1. 仅用于课题组科研/教学计算；不用于挖矿、扫描、攻击、侵权或违法内容。
2. 一人一身份；不共享 key/账户/MCP 配置，不冒用他人身份。
3. 不绕过 `labd` 队列/策略；不提交 shell/任意命令；不尝试提权。
4. 不跨用户写/删；只读也应在结果中说明来源。
5. 不把密码/token/个人隐私/受限数据放进作业参数、日志或共享区。
6. 大任务先评估、设超时、及时清理；不长期空占 GPU/磁盘。
7. 发现漏洞/异常立即报告，不利用。
8. 违反者暂停账户/队列权限，按组规处理。

---

## 8. 给 agent 的系统提示词模板

把下面这段放进 `AGENTS.md`、`CLAUDE.md` 或客户端 system prompt，能显著减少
“agent 乱提交/乱猜路径”的问题：

```text
## 工作站 MCP（server: lab）

你有 MCP server `lab`，工具：lab_workstation / lab_plan / lab_job / lab_usage。

规则：
1. 提交远程作业前必须先调用 lab_workstation 看执行器；workers 为空时告知用户并停止，
   不要假装已提交。
2. 提交前调用 lab_plan。只有 placement=remote 或用户明确要求远程时才提交；
   placement=local 时建议本机运行，不要擅自提交。
3. 提交前把 kind/argv/cwd/class/resources/timeout_sec 展示给用户确认；
   GPU、预计 >10 分钟、mem_mb > 8GB 必须确认。
4. 不要设置 force_remote，除非用户明确说“强制远程”。
5. 只提交 kind=python；不要提交 matlab（用 `labctl run matlab`）、shell、container。
6. argv[0] 用允许的 Windows Python：
   `D:\ProgramData\anaconda3\python.exe` 或已授权 conda 环境；
   cwd 用 `D:\lab-data\<用户名>\...`，不要用 `/mnt/d/...` 作为 job cwd。
7. 绝不请求、读取、回显、记录私钥、密码、token；不要把秘密放进 argv/env。
8. 不要跨用户目录写入；只读也要在报告中说明。
9. 提交后每 10–30 秒用 lab_job get 查一次；失败时用 logs 取最后 200 行；
   不要静默重试超过 2 次；重试用 idempotency_key。
10. 完成后报告 job_id、state、exit_code、日志摘要、产物路径；提醒用户清理中间文件。
11. 不要承诺 MCP 做不到的事：不能 sudo、不能改系统、不能恢复误删（P2）、
    不能上传本地文件、不能唤醒 agent。
```

---

## 9. 故障排查

### 9.1 客户端里看不到 `lab` 工具

| 检查 | 处理 |
|---|---|
| 配置文件 JSON/TOML 语法 | 用编辑器/`python -m json.tool` 校验；去掉尾逗号 |
| `command`/`args` 路径 | 用绝对路径；先跑 §5.1 的 stdio 测试 |
| Python 是否存在 | `py -3 --version`；不行换成 Python 绝对路径 |
| 是否重启客户端 | MCP server 在客户端启动时拉起 |
| 客户端日志 | 看 MCP 连接错误/退出码 |

### 9.2 `Permission denied (publickey)`

按顺序排查：

1. `LAB_USER` 是否就是管理员开通的 Linux 用户名；
2. `LAB_KEY` 是否指向**私钥**（不是 `.pub`）；
3. 公钥是否已登记、是否登记到了正确账户；
4. key 权限是否过宽（Windows OpenSSH 会拒绝）；
5. 是否用了错误的 key（`IdentitiesOnly=yes` 只提供指定的 key）。

Windows 权限修复（只在报 `Bad permissions`/`UNPROTECTED PRIVATE KEY FILE` 时）：

```powershell
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /inheritance:r
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /grant:r "$env:USERNAME:F"
```

如果 key 属主不对：

```powershell
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /setowner "$env:USERNAME"
```

### 9.3 `Connection closed by remote host` / `kex_exchange_identification`

这是**服务端**问题（sshd/WSL 没起来、端口转发异常、重启后服务未启动），
不是你的 key。处理：

1. 确认 `Test-NetConnection 192.0.2.10 -Port 2222` 是 True；
2. 找管理员检查工作站 `sshd`/WSL/端口代理；
3. 不要反复重新生成 key；换 key 不会修复服务端。

### 9.4 `Connection timed out`

- 不在校内网/VPN；
- 防火墙/路由；
- 主机地址变了。

先解决网络，再谈 MCP。

### 9.5 `Host key verification failed`

- 第一次连接：向管理员核对 host key 指纹，确认后删除旧记录再连；
- 工作站重装/换机：同样先核对，再：

```powershell
ssh-keygen -R "[192.0.2.10]:2222"
```

不要直接 `StrictHostKeyChecking=no` 绕过。

### 9.6 `ssh: command not found`

- Windows：设置 → 应用 → 可选功能 → 添加 “OpenSSH 客户端”；
- 或在 MCP 配置里设 `LAB_SSH` 为 `ssh.exe` 的绝对路径。

### 9.7 `labd 调用失败` / `No such file or directory`

- `LAB_REMOTE_CLIENT` 是否是 `/opt/lab/bin/labd-client`；
- 工作站 `labd` 是否在运行（管理员：`systemctl status labd labd-exec-tcp`）；
- 手动跑 §4.3 的 `labd-client --call hello '{}'` 验证。

### 9.8 `策略拒绝：...`

常见原因：

| 消息 | 原因 | 处理 |
|---|---|---|
| `cwd 不在允许的根目录` | 用了 `/tmp`、`C:\Users\...` 等 | 改用 `D:\lab-data\<你>\...` |
| `python 解释器必须位于 ...` | `argv[0]` 不是允许的 Python | 用 base 或已授权 conda 环境 |
| `MATLAB 需要 Windows 账户 a 的许可证` | 成员提交 `kind=matlab` | 用 `labctl run matlab` |
| `shell 作业仅管理员可用` | 提交 `kind=shell` | 用 python 脚本 |
| `resources 超出范围` | cpu/mem/gpu 超限 | 按 §6.3 范围调整 |
| `timeout_sec 超出允许范围` | >72h 或 ≤0 | 调整或拆任务 |

### 9.9 作业一直 `queued`

- `lab_workstation` 看 `workers` 是否为空/心跳是否过期；
- 执行器可能掉线（管理员看 `LAB-Executor` 任务和 `C:\ProgramData\lab\logs`）；
- 前面有长作业占着唯一执行器（当前 `max_jobs=1`，作业串行）；
- 磁盘满/环境缺失也可能导致执行器异常。

### 9.10 作业立刻 `failed`

先看 `lab_job logs`：

| 日志 | 原因 |
|---|---|
| `can't open file ...` | 脚本路径错/文件不存在 |
| `No module named ...` | 用了错误的 Python/conda 环境 |
| `Access is denied` | `labrunner` 没有该文件/目录 ACL |
| `[stderr] ...` | 作业自身报错 |
| 无输出且立刻失败 | `argv[0]`/`cwd` 不存在，或解释器不可执行 |

### 9.11 中文乱码

- MCP 传输是 UTF-8；确保客户端/终端不是 GBK 强制解码；
- Windows Python 可设 `PYTHONUTF8=1`；
- 作业输出由执行器按 UTF-8 收集；脚本里显式 `encoding="utf-8"`。

### 9.12 MCP 卡住/超时

- 每次工具调用有超时（提交 120s、用量 180s、普通 60s）；
- SSH `ConnectTimeout=10`；
- 网络抖动时重启客户端；不要并发发起大量 `lab_job` 调用；
- 长作业不要用 MCP 阻塞等待，改用轮询 `get`。

### 9.13 `lab_usage` 很慢/为空

- `scan=false` 只读缓存，可能为空；
- `scan=true` 现场扫描，慢是正常的；不要频繁扫；
- 超时 180s；大目录建议管理员在终端跑。

### 9.14 Codex 桌面版：`lab` 已启用但工具不出现

现象：设置里 `lab` 开关是开的，但新对话没有 `mcp__lab__*`；Codex 日志里是
`MCP server startup failed ... timed out awaiting tools/list after 30s`。

根因（v0.1.1 修）：Windows Python 的文本 stdout 默认用本地代码页（常见 GBK）
写中文工具描述，Codex 按 UTF-8 解析失败，于是认为 `tools/list` 没返回。

处理：

1. 确认 `lab_mcp.py` 是 **0.2.0 或更新**（连接信息只走 env，无硬编码默认值）；
2. 重启 Codex 或新建对话；
3. 确认 `~/.codex/config.toml` 的 `[mcp_servers.lab]` 路径/环境变量正确；
4. 仍不通时临时设 `LAB_MCP_DEBUG=<日志路径>` 抓 JSON-RPC 帧，复现后立刻移除。

---

## 10. 管理员发放/回收清单

### 10.1 新成员开通（按顺序）

- [ ] 确认身份，创建 Linux 账户；**不加 sudo**。
- [ ] **在 `harden-sudoers.sh` 应用前，不要把新成员加入仍带 `NOPASSWD: ALL` 的
      `labusers` 组**；否则等于发 root。先用不含 sudo 的组/权限方案。
- [ ] 接收 `.pub`；通过第二渠道核对 `SHA256` 前 8 位。
      如果对方发来私钥：拒绝，并要求重新生成（视为已泄露）。
- [ ] 写入该用户 `~/.ssh/authorized_keys`，建议选项：

      no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA... user@device

      成员 key 保留正常 shell；服务 key（labrunner）才用 forced command。
- [ ] 权限：`~/.ssh` 700，`authorized_keys` 600，属主本人。
- [ ] 以该用户测试：

      ssh -p 2222 -i <key> <user>@192.0.2.10 "id"
      ssh -p 2222 -i <key> <user>@192.0.2.10 "/opt/lab/bin/labd-client --call hello '{}'"

- [ ] 如果成员要用 conda 环境：给 `labrunner` 加该环境的读/执行 ACL，
      并实测 `labctl envs` + 一个冒烟作业。
- [ ] 发放 onboarding 包：仓库/`group-<ver>.zip`、私下发的 `config.local.json`、
      主机/端口/用户名、指南链接、`lab_mcp.py` 的 SHA256、支持联系人。
- [ ] 记录：用户、label、指纹、日期、管理员、工单号。
      目标统一入口是 `lab-keyctl audit`；当前 P1 先手工记录。

### 10.2 新设备

- [ ] 同一用户生成新 key，新 label；
- [ ] `lab-keyctl add`（实现后）/手工追加；
- [ ] 测试；
- [ ] 旧设备 key 保留或按策略吊销；
- [ ] 记录。

### 10.3 丢设备 / 离职

- [ ] 按指纹/label 删除 `authorized_keys` 条目（先备份）；
- [ ] 检查 `labd` 审计/最近登录；
- [ ] 必要时轮换该用户其他 key；
- [ ] 离职：删除全部 key、`usermod -L`/删账户、清理 sudoers、归档数据；
- [ ] 通知本人并记录。

### 10.4 `publicuser`

- 不用于个人 MCP；
- 建议禁用 SSH，或使用密码管理器保管的专用运维 key；
- 从 sudo 中移除；
- 绝不把它的 key/密码放进 MCP、群文件、共享盘。

### 10.5 扩员前必须处理的安全债

1. `labusers` 仍是 `NOPASSWD: ALL`；**未收窄前不要加新成员**。
2. 各账户仍共用旧 key（`SHA256:<OLD_KEY_FP>...`）；先完成一人一钥迁移。
3. `labadmin` 的网络/RDP/交互登录限制还没做（P2）。
4. `lab_key`/`lab-keyctl` 未实现，enrollment 靠手工，需双人核对。
5. `lab-guard`/回收站未实现；跨用户写/删除目前只警告，不拦截。

---

## 11. 分发、版本与支持

### 11.1 分发方式

| 方式 | 适用 | 注意 |
|---|---|---|
| 仓库（当前 private，未来 public） | 长期成员 | clone；私下拿 `config.local.json` 放进 `group/`；不要从共享盘运行 |
| 组内 zip（`group-<ver>.zip`） | 临时/外部成员 | 解压即含 `lab-mcp/` 与 `group/config.local.json`；核对哈希 |
| 共享目录 | **不推荐** | 可被他人替换；等于供应链攻击面 |

### 11.2 版本

- `lab_mcp.py` 的 `SERVER_INFO.version` 当前 `0.2.0`；
- 工具 schema 变更时升 minor，并在群里公告；
- 更新方式：`git pull`/换新 zip → 重跑 `lab-mcp/install.ps1` → 重启客户端；
- 不回滚到来源不明的旧包。

### 11.3 支持分层

| 层级 | 谁 | 内容 |
|---|---|---|
| L1 | 组员 | 按本指南自检，提供 `ssh -v`/MCP 错误原文 |
| L2 | 管理员 | 查 `labd`、执行器、磁盘、审计 |
| L3 | 代码维护者 | 复现 bug、修 `lab-mcp`/`labd` |

请求支持时请提供：操作系统、客户端、`ssh -V`、错误原文、`job_id`、
发生时间；**不要提供私钥/密码**。

### 11.4 推广节奏（建议）

| 阶段 | 范围 | 目标 | 退出条件 |
|---|---|---|---|
| P0 试点 | 1–2 人 | 验证指南和配置模板 | 两人能独立配通；无事故 |
| P1 小队 | 3–5 人 | 收集真实摩擦 | 平均配置 <30 分钟；Top 3 问题有答案 |
| P2 全组 | 全员 | 一人一钥 + 手工 enrollment | 共享 key 清零；审计记录完整 |
| P3 自助 | 全员 | `lab_key` + 一次性 code/CA | 自助轮换/吊销可用 |

观察指标：

- 首次配置耗时、首次作业成功率；
- 每用户支持请求数、Top 错误类型；
- 配置中出现的秘密数量（目标 0）；
- 共享 key 数量（目标 0）；
- 作业失败率/超时率/取消率；
- 工作站磁盘余量与队列等待时间。

---

## 12. 通知模板（可复制）

### 12.1 群公告（短）

```text
【工作站 MCP 内测开通】

现在可以在 ZCode / Claude Code / Codex 里直接查看工作站队列、评估本机/远端、
提交 Python 作业。

配置三步：
1) 本机生成专用 key：
   ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
2) 把 lab_ed25519.pub 发我，并当面/语音核对 SHA256 前 8 位（私钥永远不发）。
3) 按《组员配置指南》填 MCP 配置，重启客户端，让 agent 调用 lab_workstation。

注意：
- MCP 只代表你本人，不要共用 key；
- MATLAB 仍用 `labctl run matlab`，不走 MCP；
- 大任务先 `lab_plan`，不要直接占队列；
- 不要把密码/token 写进作业参数。

指南：<链接>
有问题先看指南 §9 故障排查，再来找我。
```

### 12.2 邮件（稍长）

```text
主题：工作站计算队列 MCP 使用说明（请按步骤配置）

各位：

工作站已经接入 labd 队列，并提供本地 MCP server `lab-mcp`。它让你在
ZCode/Claude Code/Codex 里直接：
- 查看队列、执行器、GPU、磁盘；
- 评估任务在本机还是工作站跑；
- 提交/查询/取消 Python 作业；
- 查看用量。

请按《工作站 MCP 组员配置与使用指南》操作，重点：
1. 每人一把专用 SSH key，私钥只留在自己机器；
2. 只把 .pub 交给管理员，并核对指纹；
3. 先裸 SSH 测试，再配 MCP；
4. 不共用 key，不用 publicuser，不放秘密到 argv/env；
5. MATLAB 继续用 `labctl run matlab`。

配置完成后请跑一个 `print(12345)` 冒烟作业，把 job_id 和状态发我确认。

指南：<链接>
支持：<联系人/群>

谢谢。
```

---

## 13. 验收清单

### 13.1 组员自检

- [ ] `ssh -V`、`py -3 --version` 正常；
- [ ] 生成 `lab_ed25519` + `.pub`，私钥未外发；
- [ ] `.pub` 已交管理员，指纹已核对；
- [ ] 裸 SSH `echo LAB_OK` 成功；
- [ ] `labd-client --call hello '{}'` 返回自己的 uid；
- [ ] MCP 配置 JSON/TOML 合法，客户端重启后能看到 4 个工具；
- [ ] `lab_workstation` 返回队列/执行器/磁盘；
- [ ] `lab_plan` 返回 placement + reasons；
- [ ] 提交 `print(12345)`，`done` 且 `exit_code=0`；
- [ ] `lab_job logs` 能看到输出；
- [ ] 知道 MATLAB/秘密/跨用户目录/清理的规则；
- [ ] 知道出问题先看指南 §9，并提供错误原文而不是私钥。

### 13.2 管理员确认

- [ ] 账户无 sudo，未加入仍带 NOPASSWD 的组；
- [ ] 公钥指纹已双渠道核对；
- [ ] `authorized_keys` 选项/权限正确；
- [ ] `labd`、`labd-exec-tcp` active；
- [ ] `lab_workstation` 里执行器在线；
- [ ] 成员能提交并完成一个 Python 冒烟作业；
- [ ] 成员看不到其他用户作业/文件（软管理下至少不应主动开放）；
- [ ] 记录已写入 registry/审计；
- [ ] 吊销/离职流程已演练。

---

## 14. FAQ

**Q1：为什么不能把私钥发给管理员，让他帮我配？**  
私钥就是你的身份。发出去后，管理员（或任何拿到文件的人）都能以你的身份登录；
出了事无法区分是谁。正确做法是只发 `.pub`。

**Q2：key 有 passphrase，MCP 提示认证失败？**  
这是必然的：MCP 固定 `-i` + `BatchMode=yes` + `IdentitiesOnly=yes`，既不会弹口令，
也不读 ssh-agent。重新生成一把**无口令**专用 key 并让管理员换掉旧公钥即可。
参见 §4.5。

**Q3：为什么建议先手动 `ssh` 一次？**  
第一次要确认 host key；MCP 不会替你确认。先手动连一次并核对指纹，后续才能非交互运行。

**Q4：能用 `publicuser` 吗？**  
不能用于个人任务。共享账户无法审计到人，也不适用一人一钥。它只用于运维/应急。

**Q5：为什么 MATLAB 不能走 MCP？**  
MATLAB 的在线/命名用户许可证绑定 Windows 账户 `a`，在 `labrunner` 下会无输出挂起。
`labctl run matlab` 会自动转发到 legacy `LAB-JobWorker`（以 `a` 运行）。

**Q6：为什么我没有 sudo？**  
P1 正在收窄 `labusers` 的 `NOPASSWD: ALL`。日常作业不需要 root；
需要修权限/挂载/服务时走管理员或后续 `lab_recover`。有 root 的成员可以绕过
`labd` 策略，所以收窄是必要的。

**Q7：为什么我的 conda 环境跑不了？**  
执行器以 `labrunner` 运行，只有管理员给过 ACL 的环境可读。先 `labctl envs`，
缺环境找管理员加权限；不要自己改 `C:\Users\<ADMIN_USER>` 的 ACL。

**Q8：为什么作业一直排队？**  
当前单执行器 `max_jobs=1`，作业串行；前面有长作业就会等。用 `lab_workstation`
看 `current` 和 `last_heartbeat`；执行器掉线时找管理员。

**Q9：MCP 会把我的本地文件传到工作站吗？**  
不会。它只发送 JSON 作业参数；作业只能读工作站上已有的路径。本机独有文件
工作站看不到，需要先把数据放到共享工作区。

**Q10：作业参数里的秘密会泄露吗？**  
会入库/审计，可能进日志。不要把密码/token 放 `argv`/`env`/`project_id`；
用作业目录里的配置文件，并设好权限。

**Q11：MCP 能帮我恢复误删文件吗？**  
当前不能。`lab_recover` 还是 P2；先找管理员，别继续写盘。

**Q12：MCP 能反向唤醒我的 agent 吗？**  
P2 才规划；当前没有这个能力。

**Q13：MCP 会拦截我本机的 `rm`/跨目录写吗？**  
当前不会。它只检查提交到 `labd` 的作业；本机动作拦截是 P2 `lab-guard`。

**Q14：能把 `labadmin` 密码放进 MCP 配置吗？**  
绝对不行。管理员凭据只留在工作站，MCP 不内置、不分发管理员账户。
如果有人给你这样的配置，拒绝并报告。

**Q15：我有多台设备怎么办？**  
每台设备一把 key，用不同 label；丢失一台只吊销那一把。不要复制私钥。

**Q16：MCP 配置可以给同组其他人用吗？**  
不行。配置里的 `LAB_USER`/`LAB_KEY` 代表你本人；共用等于共用身份。

**Q17：Windows 上用 Git Bash 的 `ssh` 可以吗？**  
优先用 Windows 原生 `C:\Windows\System32\OpenSSH\ssh.exe`。Git Bash 的 MSYS
路径转换可能把 `/opt/lab/...` 改写成 `C:/Program Files/Git/opt/...`；
MCP 已设置 `MSYS2_ARG_CONV_EXCL`，但仍建议原生 ssh。

**Q18：为什么 `lab_plan` 说 local，但我想远端跑？**  
`lab_plan` 只是建议；你可以明确说“强制远程”，agent 才应设置 `force_remote`。
不要为了“试试”占队列。

---

## 附录 A：路径速查

| 目标 | 路径 |
|---|---|
| 个人工作区（Windows） | `D:\lab-data\<你>` |
| 个人工作区（WSL） | `/mnt/d/lab-data/<你>` |
| 公共区 | `D:\lab-data\Public` / `/mnt/d/lab-data/Public` |
| Python base | `D:\ProgramData\anaconda3\python.exe` |
| Conda envs | `C:\Users\<ADMIN_USER>\.conda\envs\<name>\python.exe` |
| MCP 脚本推荐位置 | `C:\Users\<你>\AppData\Local\lab-mcp\lab_mcp.py` |
| 私钥 | `C:\Users\<你>\.ssh\lab_ed25519` |
| 公钥 | `C:\Users\<你>\.ssh\lab_ed25519.pub` |

路径转换（WSL）：

```bash
wslpath -w /mnt/d/Data\ and\ code/<LAB_USER>/proj
# D:\lab-data\<LAB_USER>\proj
```

## 附录 B：状态与接口矩阵

| 能力 | 状态 | 说明 |
|---|---|---|
| `lab_workstation` | 已上线 | 队列/执行器/磁盘 |
| `lab_plan` | 已上线 | 本机 vs 远端建议 |
| `lab_job` submit/list/get/logs/cancel | 已上线 | Python 已验证 |
| `lab_usage` | 已上线 | 缓存/现场扫描 |
| 一人一钥 enrollment | 手工可用 | `lab-keyctl` 未实现 |
| `lab_key.status/enroll/rotate/revoke` | 未实现 | 协定 §5.1；P2 |
| `lab_recover` | 未实现 | `recover_action` 当前返回 “P2 实现” |
| `lab_admin` | 未实现 | 仅规划 |
| MATLAB via labd | 拒绝 | 用 `labctl run matlab` |
| container | 未验证 | 暂不使用 |
| lab-guard/回收站/软配额 | 未实现 | P2 |
| 反向唤醒 agent | 未实现 | P2 |

## 附录 C：命令速查

```powershell
# 生成 key
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"

# 看指纹
ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"

# 裸 SSH
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <user>@192.0.2.10 "echo LAB_OK; id"

# labd 自检
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <user>@192.0.2.10 "/opt/lab/bin/labd-client --call hello '{}'"

# MCP 本地自检
@'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
'@ | py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py"

# 仅用于手动 ssh：MCP 不读 agent，带口令的 key 在 MCP 里仍会失败
ssh-add "$env:USERPROFILE\.ssh\lab_ed25519"
ssh-add -l

# 删除旧 host key（确认后）
ssh-keygen -R "[192.0.2.10]:2222"

# 修 key 权限（报 Bad permissions 时）
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /inheritance:r
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /grant:r "$env:USERNAME:F"
```

---

## 附录 D：文档维护

- 本指南与 `MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`、`P1-STATUS.md` 同步更新；
- 工具 schema/配置字段变化时，更新 §4.5、§6、附录 B；
- 新增能力（`lab_key`、`lab_recover`、`lab-guard`）时，把“未实现”改为实际状态，
  并补验收步骤；
- 任何“把管理员凭据放进 MCP”的建议都应被拒绝，并按协定 §6.6 处理。

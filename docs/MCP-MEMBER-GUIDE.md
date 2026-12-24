# MCP 组员参考手册

> **受众**：已经完成接入、需要查字段/排错的组员。
> **第一次配置不要从本文件开始**——按 [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md)
> 做一遍；只想看最短路径用 [`MCP-QUICKSTART.md`](MCP-QUICKSTART.md)。
>
> **权威性**：本文件是**工具集、作业字段、路径规则、故障排查**的唯一事实源。
> 连接变量见 [`../lab-mcp/README.md`](../lab-mcp/README.md)；身份策略见
> [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)；
> 管理员操作见 [`MCP-ADMIN-RUNBOOK.md`](MCP-ADMIN-RUNBOOK.md)。
>
> **最后核对**：2026-12-02（`lab-mcp 0.6.1` / `labd 0.1.0`）。字段与行为以代码为准；
> 本文与代码不一致时，先改本文。

---

## 1. 它是什么

### 1.1 一句话

`lab-mcp` 是**你本机**的一个 stdio 进程。它用**你自己的 SSH 身份**登录工作站，
大部分工具调用 `/opt/lab/bin/labd-client`，把结果整理成受控工具返回给 agent。
它不是远程桌面、不是共享服务、不是管理员通道。

```text
你的机器（较不可信）                         工作站（较可信）
┌───────────────────────────┐              ┌────────────────────────────────┐
│ ZCode / Claude / Codex    │              │ sshd :2222                     │
│   └─ agent                │              │   ├─ 你的 Linux 账户            │
│       └─ lab-mcp（本机）  │  你的 SSH key │   └─ labexec（forced command） │
│           └─ ssh.exe ─────┼─────────────►│                                │
│                           │              │ labd（root，Unix socket）      │
│ 配置只放 key 路径          │              │   ├─ 队列/策略/审计             │
└───────────────────────────┘              │   └─ labd-exec-tcp             │
                                           │        └─ Windows labrunner    │
                                           │             └─ Job Object      │
                                           └────────────────────────────────┘
```

四个关键点：

1. **身份由 SSH 登录账户决定**，不是由 MCP 配置里的字符串决定。`LAB_USER` 必须是你自己的账户。
2. 每次工具调用都新起一个 `ssh`，没有常驻连接、没有额外 token。
   `lab_workstation`/`lab_plan`/`lab_job`/`lab_exec`/`lab_usage` 走
   `labd-client`；`lab_put`/`lab_get`/`lab_ssh`/`lab_shell` 走成员 shell
   （后两者默认开启，`LAB_DISABLE_SSH=1` 可关）。
3. `lab-mcp` 以你的 OS 用户权限运行，能读你有权限读的本地文件；只给你信任的 agent 开。
4. 作业最终在 **Windows** 侧由 `labrunner` 执行，所以作业里的路径要用 **Windows 路径**；
   `lab_put`/`lab_get` 接受 Windows 路径，但实际写入走 WSL 的 `/mnt/<盘符>/...` 映射。

### 1.2 术语

| 术语 | 含义 |
|---|---|
| **labd** | 工作站 WSL 里的 root 控制面：队列、调度、策略、审计、SQLite |
| **执行器 / labrunner** | Windows 侧的非管理员执行账户，通过 SSH 反向拉取作业 |
| **成员** | 有个人 Linux 账户、能提交作业的人 |
| **管理员** | 能开户、发钥、看全队列、维护 labd 的人 |
| **job** | 一次 typed 作业：`kind` + `argv` + `cwd`（可省略，默认工作区）+ 资源 + 超时 |
| **enrollment** | 把成员公钥登记到其 Linux 账户的 `authorized_keys` |
| **legacy worker** | MATLAB 专用旧通道，以管理员交互账户运行 |

### 1.3 当前能力边界

| 能力 | 状态 |
|---|---|
| `lab_workstation` / `lab_plan` / `lab_job` / `lab_usage` | **已上线**（经 labd） |
| `lab_exec` 同步短 Python 作业 | **已上线**（经 labd；默认 60s） |
| `lab_put` / `lab_get` 小文件读写 | **已上线**（SSH；限个人工作区，默认 ≤8MB） |
| `lab_ssh` 一次性原生命令 | **默认开启**（`LAB_DISABLE_SSH=1` 可关；绕过 labd） |
| `lab_shell` tmux 持久会话 | **默认开启**（open/send/read/list/close；绕过 labd） |
| `kind=python` 提交、查询、日志、取消 | **已上线** |
| `kind=matlab`（成员） | **拒绝**；用 `labctl run matlab` |
| `kind=shell`（成员） | **拒绝**；仅管理员 |
| `kind=container` | **已移除**；不要使用 |
| 任意大小文件传输、目录同步 | **未实现**；小文件用 `lab_put`/`lab_get`，大目录找管理员 |
| `lab_key` / `lab_recover` / `lab_admin` | **未实现**（未排期；当前由管理员开户/发钥） |

> 不要对 agent 说「帮我登记 key / 恢复误删 / 改系统」——它做不到。MCP 只做受控作业。

---

## 2. 工具参考

### 2.1 `lab_workstation`

无参数。返回工作站当前状态：

```json
{
  "states": {"queued": 0, "running": 0, "done": 12, "failed": 1},
  "workers": [
    {
      "id": "<WORKSTATION>-labrunner",
      "host": "<WORKSTATION>",
      "capacity": {"cpu_slots": 28, "gpu_slots": 1, "max_jobs": 1},
      "used_cpu": 0,
      "used_gpu": 0,
      "current": null,
      "queue": 0,
      "last_heartbeat": "2026-11-30T15:10:59"
    }
  ],
  "capacity": {"cpu_slots": 28, "gpu_slots": 1, "max_jobs": 1},
  "disk": {"total_gb": 1511.2, "used_gb": 1409.3, "free_gb": 101.9, "percent": 93.3},
  "queue": 0,
  "running": 0
}
```

怎么读：

| 字段 | 含义 | 异常信号 |
|---|---|---|
| `workers=[]` | 执行器没连上 | 不要提交；找管理员 |
| `last_heartbeat` 很旧 | 调度器会跳过该执行器 | 作业可能一直排队 |
| `used_cpu=28/28` 且 `current=null` | 容量账目可能未回收 | 找管理员 |
| `disk.free_gb` 很小 | 数据盘余量低 | 先清理自己的中间文件 |

### 2.2 `lab_plan`

输入：

| 字段 | 类型 | 说明 |
|---|---|---|
| `kind` | `python` / `matlab` | 评估用；成员实际只提交 `python`。`container` 已从 schema 和 labd 移除 |
| `class` | `interactive` / `cpu` / `gpu` / `batch` / `io` | 资源类别 |
| `est_sec` | 整数 | 预估时长（秒），默认 1800 |
| `est_mem_gb` | 数字 | 预估内存（GB） |
| `requires_gpu` | 布尔 | 是否必须 GPU |
| `project_mode` | `local` / `hybrid` / `remote` | 项目整体位置 |
| `force_remote` | 布尔 | 强制远端；只有用户明确要求时才用 |

判定顺序（与代码一致）：

1. `project_mode=remote` → `remote`；
2. `requires_gpu=true` 且本机探测不到 GPU → `remote`；
3. `est_mem_gb` 存在，且本机可用内存 `< est_mem_gb × 1.4` → `remote`；
4. 本机 CPU 负载 `> 70%` → `remote`（仅 Windows 探针有该字段）；
5. `force_remote=true` → `remote`；
6. 否则 `local`。

注意：

- 本机探针是**瞬时采样**，不是基准测试；大任务把 `est_mem_gb` / `est_sec` 报真实值。
- `hybrid` 不会短路，仍按本机资源判断。
- Windows 的 GPU 探测依赖 `nvidia-smi` 在 PATH；探测不到会误判「本机无 GPU」。
- `placement=local` 只是建议，MCP **不会**自动在本机执行；由你和 agent 决定。
- `force_remote` 不要由 agent 自行设置。

返回形如：

```json
{
  "decision": {"placement": "remote", "reasons": ["local CPU load 82.0% > 70%"]},
  "local": {"system": "Windows", "cpu_load_pct": 82.0, "mem_avail_gb": 6.2, "disk_free_gb": 120.0},
  "remote": {"queue": {"queued": 0, "ahead_est_sec": 0}, "eta_p50_sec": 1800,
             "capacity": {"cpu_slots": 28, "gpu_slots": 1, "max_jobs": 1}}
}
```

### 2.3 `lab_job`

#### action 一览

| action | 必填 | 说明 |
|---|---|---|
| `submit` | `job` | 提交作业，返回 `job_id` / 队列位置 / ETA |
| `list` | 无 | 默认只看自己的；`state` 过滤；`limit` 最大 500 |
| `get` | `job_id` | 详情 + 当前 ETA + `exit_code` |
| `logs` | `job_id` | 最后 200 行（stdout+stderr），最多 512KB |
| `cancel` | `job_id` | 取消排队/运行作业，杀进程树 |

#### submit 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `kind` | 是 | 成员只用 `python`；`matlab`/`shell` 对成员拒绝；`container` 已移除 |
| `argv` | 是 | 非空字符串数组；`argv[0]` 必须是允许的解释器 |
| `cwd` | 否（推荐显式） | **Windows 路径**；省略时用 `LAB_WORKSPACE`。显式时必须在允许的根目录下；跨成员目录会警告 |
| `class` | 否 | 默认 `cpu`；`interactive`/`cpu`/`gpu`/`batch`/`io` |
| `timeout_sec` | 强烈建议 | 1–259200（72h）；不填可能一直跑 |
| `est_sec` | 否 | 排队 ETA 用；不填按类别估算 |
| `resources` | 否 | `{cpu_slots, mem_mb, gpu}`；`cpu_slots` 1–64，`mem_mb>0`，`gpu` 0/1 |
| `env` | 否 | 字符串键值对；**不要放秘密**，会入库/审计 |
| `project_id` | 否 | 项目标识；省略时按 cwd 推断（工作区下第一段目录名） |
| `priority` | 否 | 0–100，默认 0；不是抢占 |
| `idempotency_key` | 否 | 重试去重；只对未结束作业生效 |

返回形如：

```json
{
  "job_id": "20261130-151234-1a2b3c4d",
  "state": "queued",
  "warnings": [],
  "queue_position": 1,
  "eta_seconds": 1800,
  "cwd": "<LAB_WORKSPACE>"
}
```

`job_id` 格式是 `<年月日>-<时分秒>-<8位十六进制>`。`warnings` 必须展示给用户；
例如 `cwd 位于其他成员目录：<name>`。

#### 示例 A：最小 Python 冒烟

```json
{
  "kind": "python",
  "argv": ["<PYTHON_BASE>", "-c", "print(12345)"],
  "cwd": "<LAB_WORKSPACE>",
  "class": "interactive",
  "timeout_sec": 60,
  "resources": {"cpu_slots": 1, "mem_mb": 512, "gpu": 0}
}
```

#### 示例 B：Conda 环境 + GPU

```json
{
  "kind": "python",
  "argv": [
    "<CONDA_ENVS>\\lstm_env\\python.exe",
    "<LAB_WORKSPACE>\\proj\\train.py",
    "--epochs", "10"
  ],
  "cwd": "<LAB_WORKSPACE>\\proj",
  "class": "gpu",
  "timeout_sec": 7200,
  "est_sec": 3600,
  "resources": {"cpu_slots": 8, "mem_mb": 16384, "gpu": 1},
  "env": {"PYTHONUNBUFFERED": "1"},
  "project_id": "proj",
  "idempotency_key": "train-20261130-1"
}
```

#### 示例 C：长批处理

```json
{
  "kind": "python",
  "argv": ["<PYTHON_BASE>", "<LAB_WORKSPACE>\\proj\\batch.py"],
  "cwd": "<LAB_WORKSPACE>\\proj",
  "class": "batch",
  "timeout_sec": 21600,
  "est_sec": 14400,
  "resources": {"cpu_slots": 16, "mem_mb": 32768, "gpu": 0},
  "project_id": "batch-2026-11"
}
```

#### 不要这样写

| 写法 | 结果 |
|---|---|
| `kind: "matlab"` | 成员被拒绝；用 `labctl run matlab` |
| `kind: "shell"` | 成员被拒绝 |
| `kind: "container"` | 策略已移除该 kind，拒绝 |
| `argv[0]` 指向 `cmd.exe` / `bash` / 任意 exe | 拒绝；python 必须是允许的解释器 |
| `cwd` 用 `/mnt/...` | Windows 执行器打不开；用 `<DATA_ROOT_WIN>\...` |
| `cwd` 指向其他成员目录 | 允许但返回 warning；写入前先征得同意 |
| `env` 放 token/password | 会入库/审计/可能进日志；不要做 |

#### 查询 / 日志 / 取消

```json
{"action": "get", "job_id": "<JOB_ID>"}
```

主要看 `state` / `exit_code` / `error` / `peak_rss_mb`。

```json
{"action": "logs", "job_id": "<JOB_ID>"}
```

只返回最后 200 行；完整日志在 `/var/log/labd/jobs/<JOB_ID>.log`（管理员可看）。

```json
{"action": "cancel", "job_id": "<JOB_ID>"}
```

取消会杀整棵进程树；状态变 `canceled`，容量释放可能有几秒延迟。

轮询建议：

- 每 10–30 秒一次 `get`，不要 tight loop；每次调用都是一次 SSH。
- 长作业优先看 `lab_workstation` 的 `current`，不必频繁 `get`。
- MCP 没有 `wait` action；终端里可用 `labctl job wait <job_id> [秒]`。

### 2.4 `lab_exec`

同步跑一个**短作业**。内部是 `submit` + `job.wait` + `job.logs`，
仍然走 labd 的策略、队列、超时和审计；只是默认用 `interactive` 类别，
并在 `wait_sec` 内直接把结果返回。

输入：

| 字段 | 必填 | 说明 |
|---|---|---|
| `code` | 三选一 | Python 源码，≤4000 字符；解释器由 `LAB_PYTHON` 或 `labd status.python_base` 提供 |
| `argv` | 三选一 | 完整命令数组；`argv[0]` 必须是允许的 Python/conda 解释器 |
| `win_argv` | 三选一 | Windows 命令数组，如 `["cmd.exe","/c","ipconfig"]`；以 `labrunner` 非管理员执行，无 GUI/UAC |
| `cwd` | 否 | Windows 绝对路径；省略时用 `LAB_WORKSPACE` |
| `timeout_sec` | 否 | 1–300，默认 60；执行器到点杀进程树 |
| `wait_sec` | 否 | 1–300，默认 `timeout_sec+5`；超过就先返回 `job_id` |
| `env` | 否 | 字符串键值对；MCP 默认注入 `PYTHONIOENCODING=utf-8` |

示例（列目录）：

```json
{"code": "import os; print(os.getcwd()); print(sorted(os.listdir('.'))[:10])"}
```

示例（Windows 命令）：

```json
{"win_argv": ["cmd.exe", "/c", "ver"]}
{"win_argv": ["powershell.exe", "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"]}
{"win_argv": ["nvidia-smi.exe", "--query-gpu=name,memory.used", "--format=csv,noheader"]}
```

返回：

```json
{
  "job_id": "20261202-070204-3366f751",
  "state": "done",
  "exit_code": 0,
  "cwd": "<LAB_WORKSPACE>",
  "elapsed_sec": 2.6,
  "timed_out": false,
  "output": "<stdout/stderr 合并后的最后 400 行>",
  "truncated": false
}
```

规则：

- `lab_exec` 提交的 `kind` 仍是 `python`，`argv[0]` 必须是 Python；
  `win_argv` 会包一层 Python `subprocess`，以 `labrunner` 身份运行目标 Windows 命令。
- `win_argv` **不是提权**：没有管理员、没有 GUI/UAC；机器级安装仍要找管理员。
- `state=done` 表示退出码 0；`failed` 看 `exit_code` 和 `output`；`timeout` 时
  `exit_code` 可能为 `null`。
- `timed_out=true` 只表示**本地等够了**，作业仍在跑；用 `lab_job get/logs` 继续跟，
  或用 `lab_job cancel`。
- 输出只回最后 400 行、最多 16000 字符；完整日志用 `lab_job logs`。
- `code` 超过 4000 字符会报错：先 `lab_put` 写成 `.py`，再用
  `argv=["<PYTHON_BASE>", "<LAB_WORKSPACE>\\proj\\x.py"]` 运行。
- Windows Python 默认按 GBK 写 stdout；MCP 已默认注入 `PYTHONIOENCODING=utf-8`，
  中文路径/文本不再乱码。显式传 `env.PYTHONIOENCODING` 会覆盖默认值。

### 2.5 `lab_put`

把一个小文件写进个人工作区。**直连 SSH，不经过 labd**。

输入：

| 字段 | 必填 | 说明 |
|---|---|---|
| `path` | 是 | 相对工作区的路径（`proj/a.py`）或 Windows 绝对路径；必须在 `LAB_WORKSPACE` 下 |
| `content` | 是 | 文件内容 |
| `encoding` | 否 | `utf-8`（默认）或 `base64`（二进制） |
| `overwrite` | 否 | 默认 `false`；目标已存在则报错，避免误覆盖 |
| `mkdir` | 否 | 默认 `false`；为 `true` 时自动创建父目录 |

示例：

```json
{"path": "proj/prep.py", "content": "print('hello')\n", "mkdir": true}
```

返回 `{"path": "D:\\...\\proj\\prep.py", "posix": "/mnt/d/.../prep.py", "bytes": 14}`。

限制：

- 单文件默认 ≤8MB（`LAB_XFER_MB` 可调，1–64）；
- 路径必须在工作区内；`..`、其他成员目录、`/etc` 等会被拒绝；
- 写入身份是你的 Linux 用户，不是 `labrunner`；数据盘通常 0777，执行器能读；
- 它**不经过 labd 审计**，只受 MCP 本地路径检查保护；不要把敏感内容写进共享目录。

典型工作流：`lab_put` 写脚本 → `lab_exec`/`lab_job` 运行 → `lab_get` 读结果。

### 2.6 `lab_get`

读取个人工作区内的小文件。**直连 SSH，不经过 labd**。

输入：

| 字段 | 必填 | 说明 |
|---|---|---|
| `path` | 是 | 必须在 `LAB_WORKSPACE` 下 |
| `encoding` | 否 | `auto`（默认）/ `utf-8` / `base64`；`auto` 能按 UTF-8 解码且无 NUL 时返回文本，否则 base64 |
| `max_bytes` | 否 | 读取上限；默认 `LAB_XFER_MB`，超过则截断并置 `truncated=true` |

返回文本示例：

```json
{"path": "D:\\...\\out.txt", "encoding": "utf-8", "text": "...", "bytes": 123, "truncated": false}
```

二进制返回 `{"encoding": "base64", "data": "..."}`。只用于日志、配置、小结果；
大文件用 `lab_ssh` 的 `tail`/`grep`/`rsync` 或找管理员。

### 2.7 `lab_ssh`（默认开启）

在**你的 Linux 账户**执行一条一次性命令，最接近原生 ssh。默认注册；
只想保留 labd 工具时，在 MCP 配置的 `env` 里设 `"LAB_DISABLE_SSH": "1"`
并重启客户端。

输入：

| 字段 | 必填 | 说明 |
|---|---|---|
| `command` | 是 | 交给远端 shell 的命令字符串 |
| `cwd` | 否 | 工作站 Windows 路径或 `/mnt/...`；省略时用 `LAB_WORKSPACE` |
| `timeout_sec` | 否 | 1–600，默认 60 |

示例：

```json
{"command": "pwd; df -h .; uname -s"}
{"command": "tar czf proj-20261202.tar.gz proj", "cwd": "<LAB_WORKSPACE>"}
```

返回 `exit_code` / `stdout` / `stderr` / `cwd` / `timed_out` / `duration_sec`；
stdout 最多 32KB、stderr 8KB。

**它和 `lab_shell` 都是绕过 labd 的直连通道**：

- 没有 `cwd` 白名单、没有 `kind` 校验、没有资源记账、没有 labd 审计；
- `<DATA_ROOT>` 下各成员目录是 0777，一条 `rm -rf` 可以跨成员；
- agent 可能被 prompt injection 利用；不需要时用 `LAB_DISABLE_SSH=1` 关掉；
- 无 PTY：`vim`、`top`、`sudo` 密码提示、`ssh -t` 都不能用；
- 本地超时会杀掉 `ssh`，远端进程可能继续跑；必要时用 `pkill` 收尾。

### 2.8 `lab_shell`（默认开启，tmux 会话）

在**你的 Linux 账户**维护一个 tmux 会话，解决一次性命令做不了的事：
REPL、交互式工具、断线后继续跑的长任务。

输入：

| 字段 | 必填 | 说明 |
|---|---|---|
| `action` | 是 | `open` / `send` / `read` / `list` / `close` |
| `session` | 否 | 名字（字母/数字/`._-`，≤32）；自动加 `lab-` 前缀，默认 `main` |
| `cwd` | 否 | `open` 的工作目录；省略时用 `LAB_WORKSPACE` |
| `command` | 否 | `open` 时启动的命令（用 `bash -lc` 执行） |
| `text` | 否 | `send` 的文本，≤4000 字符；多行逐行发送 |
| `enter` | 否 | `send` 后是否回车，默认 `true` |
| `lines` | 否 | `read` 的行数，默认 80，最大 500 |

典型流程：

```json
{"action": "open", "session": "repl", "command": "python3 -q"}
{"action": "send", "session": "repl", "text": "print(6*7)"}
{"action": "read", "session": "repl", "lines": 20}
{"action": "close", "session": "repl"}
```

规则：

- 会话名统一加 `lab-` 前缀，`list` 也只列 `lab-` 会话，不会影响你自己的 tmux；
- `open` 时用 `remain-on-exit on`：命令退出后仍能 `read` 最后输出；
- `send` 是逐行输入，`read` 是当前窗格最近 N 行（`capture-pane`）；
  命令有输出需要一点时间，`send` 后稍等再 `read`，或间隔轮询；
- 会话在 SSH 断开后仍然存在，适合 `nohup`/训练/交互式调试；
- 工作站未安装 tmux 时返回明确错误，找管理员安装；
- 它和 `lab_ssh` 一样绕过 labd 审计；需要排队/资源记账的作业仍用 `lab_job`。

### 2.9 `lab_usage`

输入：`{"scan": true|false}`。

- `scan=false`（默认）：读最近一次缓存，可能为空或偏旧；
- `scan=true`：现场扫描，可能很慢（MCP 超时 180s）。

返回成员/项目大小与数据盘余量。当前没有硬配额；大目录和中间文件靠自觉 +
管理员提醒。定期看一眼，尤其是长期跑实验的人。

---

## 3. 作业规范

### 3.1 Windows 路径 vs WSL 路径

| 用途 | 作业里用（Windows） | 终端里用（WSL） |
|---|---|---|
| 个人工作区 | `<LAB_WORKSPACE>`（实际路径由安装器写出） | `<DATA_ROOT>/<你>` |
| 公共区 | `<DATA_ROOT_WIN>\Public` | `<DATA_ROOT>/Public` |
| Python base | `<PYTHON_BASE>` | 由管理员给出的 WSL 路径 |
| Conda envs | `<CONDA_ENVS>\<name>\python.exe` | 同上 |
| `lab_put`/`lab_get` | Windows 路径或相对工作区 | 内部映射到 `/mnt/<盘符>/...` |

规则：

- 作业的 `cwd` / `argv` 用 **Windows 路径**；执行器在 Windows 上。
- `cwd` 可以省略，MCP 会用 `<LAB_WORKSPACE>`；新项目建议显式用
  `<LAB_WORKSPACE>\<project>`，避免把不同项目的文件堆在工作区根目录。
- `/mnt/<drive>/...` 是 WSL 视角，Windows 执行器会报 `directory name is invalid`。
  例外是 `lab_put`/`lab_get`/`lab_ssh`：它们本来就走 Linux，可以接受 `/mnt/...`。
- 在 WSL 里可以用 `wslpath -w /mnt/<drive>/...` 转换。
- 只写自己的目录；跨成员目录只读，写入前征得对方同意。

### 3.2 解释器

- `python` 的 `argv[0]` 必须位于配置的 base 或 conda envs 根下；
- 成员默认用 `<PYTHON_BASE>`；需要第三方包时用已授权的 conda 环境；
- 执行器以 `labrunner` 运行，只有管理员给过 ACL 的环境可读；
- 先用 `labctl envs` 看可用解释器，缺环境找管理员加 ACL；
- 不要自己改 `C:\Users\...` 的 ACL。

### 3.3 资源与超时

- `timeout_sec` 一定要设；超时会被 Job Object 整棵杀树；
- `resources` 写真实值；写大队列会等到你，占不满也不会替你放大；
- `gpu=1` 但 `class` 不是 `gpu` 时，策略会按 `gpu` 处理并给 warning；
- 当前单执行器 `max_jobs=1`，作业串行；长作业会挡住后面的人。

### 3.4 跨成员目录

- 读别人的数据：可以，但报告里要说明来源；
- 写/删别人的目录：先征得同意，再提交；
- `cwd` 位于其他成员目录时，`labd` 返回 warning 但**放行**（P1 软管理）；
- 不要用 agent 批量改别人目录。

### 3.5 MATLAB

MATLAB 的在线/命名用户许可证绑定管理员的交互账户；在 `labrunner` 下会无输出挂起。
因此：

- 成员提交 `kind=matlab` 会被拒绝；
- 用 `labctl run matlab -- <你的 .m 文件>`，它转发到 legacy worker；
- 管理员可用 `LAB_MATLAB_BACKEND=labd` 覆盖（仅在许可证问题解决后）。

### 3.6 文件夹：SSHFS 挂载 / rsync / tar

MCP 的 `lab_put`/`lab_get` 只适合脚本和配置，不适合项目目录。常用两种方式：

**A. SSHFS 挂载（像本地文件夹）**

- 只挂个人工作区，不要把整个 `<DATA_ROOT>` 挂进来；
- Windows 需要 WinFsp + SSHFS-Win（**一次机器级管理员安装**，之后挂载不需要管理员）；
  管理员可以在受管机器上统一装；没有管理员的 BYOD 机器不要为此开管理员，
  退到下面的 rsync/tar；
- macOS 需要 macFUSE + sshfs；Linux 装 `sshfs` 即可；
- 建议参数：`reconnect,ServerAliveInterval=15,ServerAliveCountMax=3`；
- 大量小文件（`git status`、`node_modules`）会慢；大数据集不要靠它。

安装器已经在 `~/.ssh/config` 写好 `Host lab`，SSHFS 可直接复用这把 key。
Windows 的 `net use` UNC 语法随 SSHFS-Win 版本略有差异，先用一个小目录验证
`net use` 能列目录，再挂工作区；不要让 agent 直接挂整个数据盘。

**B. rsync / tar（不装驱动）**

`ssh lab` 配好后，本机有 `rsync` 时：

```bash
rsync -av --delete ./proj/ lab:"/mnt/d/<DATA_ROOT>/<你>/proj/"
rsync -av lab:"/mnt/d/<DATA_ROOT>/<你>/out/" ./out/
```

Windows 没有自带 `rsync`，用系统自带的 `scp`：

```powershell
scp -r .\proj lab:"/mnt/d/<DATA_ROOT>/<你>/"
scp -r lab:"/mnt/d/<DATA_ROOT>/<你>/out" .\out
```

`scp` 可能打印 `remote setstat ... Permission denied` 警告；文件仍会传过去，
用 `ssh lab "find ... -type f"` 核对即可。大数据/增量同步再装 `rsync`
（WSL 或 Git Bash），或在 WSL 里跑 `rsync -av`。

规则：

- 路径只写自己的目录；`Public` 只读；
- `--delete` 会删远端多余文件，先在测试目录跑一遍；
- 传完用 `lab_get`/`lab_job` 或 `ssh lab ls` 核对文件数和大小；
- 数据集用 rsync/tar，代码目录用 SSHFS 或 git，不要用 `lab_put` 逐文件搬。

### 3.7 Windows 命令与安装软件

**能做什么**

- 跑 Windows CLI：`lab_exec` 的 `win_argv`，身份是 `cydlab\labrunner`，非管理员、无 GUI。
  适合 `cmd.exe`、`powershell.exe`、`nvidia-smi.exe`、便携版 CLI、批处理脚本。
- 装 Python 包到**自己的工作区**：

  ```json
  {"code": "import subprocess,sys; t=r'<LAB_WORKSPACE>\\pylibs'; p=subprocess.run([sys.executable,'-m','pip','install','--target',t,'numpy'],capture_output=True,text=True); print(p.stdout); print(p.stderr); sys.exit(p.returncode)", "timeout_sec": 300}
  ```

  之后用 `env={"PYTHONPATH":"<LAB_WORKSPACE>\\pylibs"}` 或在代码里
  `sys.path.insert(0, ...)` 导入。大包用 `lab_job` 给更长 `timeout_sec`。
- 装便携软件：下载/解压到 `<LAB_WORKSPACE>\tools\...`，用 `win_argv` 直接跑。

**不能做什么**

- **不要 `pip install --user`**：`labrunner` 是共享账户，`--user` 会装进
  它的 `%APPDATA%\Python\...`，影响所有成员的作业。
- 不能做机器级安装：MSI/驱动/服务/计划任务/防火墙规则需要管理员和交互桌面；
  `winget` 在 `labrunner` 的 PATH 里也没有，UAC 也无法确认。
- `lab_ssh`/`lab_shell` 不能跑 Windows exe：工作站 WSL interop 已关闭，
  `/mnt/c/.../cmd.exe` 会报 `Exec format error`；这是有意的安全边界，不要打开。
- MATLAB 工具盒/许可证类安装仍走管理员。

**GUI/COM（SolidWorks 等）**：需要交互式桌面，不能用 `lab_exec`/`lab_ssh`
（`labrunner` 在 session 0）。走交互式 worker：
`labctl run ps "& '<script.ps1>'"`，或找管理员。DCOM 权限不是桌面；
不要为 `labrunner` 开 DCOM 激活权限。`initialize.instructions` 已写明这条边界。

需要机器级软件时，把名称、版本、用途、许可证发给管理员；由管理员在 RDP/控制台
安装，或放进 `Public/Tools` 作为共享便携版。`labops` agent 只处理非管理员、
workspace 范围的日常运维；机器级安装/服务不纳入 agent，也不做人工审批流程。

---

## 4. 安全与隐私

### 4.1 身份与 key

- 一人一身份，一设备一钥；不共用 key、不共用配置。
- `LAB_KEY` 是私钥**路径**，不是内容；私钥不进 MCP 配置、聊天、仓库、共享盘。
- MCP 固定用 `-i <key> -o BatchMode=yes -o IdentitiesOnly=yes`：
  - 无口令 key 直接可用；
  - 有口令 key 无法解锁，ssh-agent 也不在调用链里；
  - 所以 MCP 专用 key 必须**无口令**，靠文件 ACL 保护。
- 丢设备立即找管理员吊销；换设备重新生成，不复制私钥。

### 4.2 不要把秘密放进作业

`argv`、`env`、`cwd`、`project_id` 都会进 SQLite/审计/日志。不要放：

- 密码、token、私钥、cookie；
- 个人隐私、受限数据；
- 别人的账户信息。

需要配置时，把配置文件放在作业目录并设好权限，让脚本自己读。

### 4.3 共享区不是保险箱

`<DATA_ROOT>` 是软性管理，其他成员可能读得到；不要放敏感数据。
`labd` 策略是防误操作，不是硬隔离；有 root 的人可以绕过。

### 4.4 Do / Don't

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
| 短命令用 `lab_exec`，长任务用 `lab_job` | 用 `lab_exec` 跑几小时的训练 |
| 小文件用 `lab_put`/`lab_get` | 用它传大数据集 |
| 交互/长任务用 `lab_shell` | 用一次性 `lab_ssh` 跑 REPL |
| 不需要直连时设 `LAB_DISABLE_SSH=1` | 在共享账户上默认开直连 |

### 4.5 直连通道（`lab_put` / `lab_get` / `lab_ssh` / `lab_shell`）

这四个工具不经过 labd，边界和 labd 工具不同：

| | labd 工具 | 直连工具 |
|---|---|---|
| 身份 | Linux 账户 → labd → Windows `labrunner` | 你的 Linux 账户直接执行 |
| 路径检查 | labd 的 `allowed_roots` / `deny_roots` | `lab_put`/`lab_get` 只查工作区前缀；`lab_ssh`/`lab_shell` 不查 |
| 审计 | SQLite 审计 + 作业日志 | 无 labd 记录 |
| 资源/超时 | 队列、fair-share、进程树超时 | 只有本地 ssh 超时 |
| 默认开启 | 是 | 是；`LAB_DISABLE_SSH=1` 可关掉 ssh/shell |

因此：

- 不要用 `lab_put` 写别人的目录（会被 MCP 拒绝）或写敏感数据（直连，无审计）；
- `lab_ssh`/`lab_shell` 是**交互/探索通道**，不是日常提交通道；能用 `lab_exec` 就用 `lab_exec`；
- 任何"删除/移动/批量替换"命令，先在 `cwd` 里 `pwd` + `ls` 确认，再执行。

---

## 5. 推荐工作流

### 5.1 人 + agent 的闭环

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

### 5.2 放置策略

| 场景 | 建议 |
|---|---|
| 本机空闲、任务 < 5 分钟 | 本机跑，别占队列 |
| 本机 CPU 忙/内存不够 | 远端，`class=cpu`/`batch` |
| 需要 GPU | 远端，`class=gpu` + `gpu=1`；不要空占 |
| 项目代码/数据都在工作站 | `project_mode=remote` |
| 短交互调试 | 本机；远端队列不适合反复试错 |
| 长批处理 | 远端，`class=batch`，真实 `timeout_sec`/`est_sec` |
| 大内存 | 真实填 `est_mem_gb`/`mem_mb`；虚报会 OOM 或影响他人 |

### 5.3 给 agent 的系统提示词

把下面这段放进 `AGENTS.md`、`CLAUDE.md` 或客户端 system prompt：

```text
## 工作站 MCP（server: lab）

你有 MCP server `lab`，工具：lab_workstation / lab_plan / lab_job / lab_usage。

规则：
1. 个人工作区是 <LAB_WORKSPACE>；lab_job 省略 cwd 时默认用它。新项目用
   <LAB_WORKSPACE>\<project>，project_id 省略时按工作区下第一段目录推断；
   不要写入其他成员目录。
2. 提交远程作业前必须先调用 lab_workstation 看执行器；workers 为空时告知用户并停止，
   不要假装已提交。
3. 提交前调用 lab_plan。只有 placement=remote 或用户明确要求远程时才提交；
   placement=local 时建议本机运行，不要擅自提交。
4. 提交前把 kind/argv/cwd/class/resources/timeout_sec 展示给用户确认；
   GPU、预计 >10 分钟、mem_mb > 8GB 必须确认。
5. 不要设置 force_remote，除非用户明确说“强制远程”。
6. 只提交 kind=python；不要提交 matlab（用 `labctl run matlab`）或 shell。
7. argv[0] 用允许的 Windows Python：<PYTHON_BASE> 或已授权 conda 环境；
   cwd 用 <LAB_WORKSPACE>\...，不要用 /mnt/... 作为 job cwd。
8. 绝不请求、读取、回显、记录私钥、密码、token；不要把秘密放进 argv/env。
9. 不要跨用户目录写入；只读也要在报告中说明。
10. 提交后每 10–30 秒用 lab_job get 查一次；失败时用 logs 取最后 200 行；
    不要静默重试超过 2 次；重试用 idempotency_key。
11. 完成后报告 job_id、state、exit_code、日志摘要、产物路径；提醒用户清理中间文件。
12. 不要承诺 MCP 做不到的事：不能 sudo、不能改系统、不能恢复误删、
    不能唤醒 agent；文件只能读写个人工作区内的小文件（lab_put/lab_get，默认 ≤8MB）。
13. 短命令/看目录/读文件用 lab_exec；几十秒以上的任务用 lab_job；
    需要落盘脚本时先用 lab_put 再运行。
14. lab_ssh/lab_shell 默认开启，但只在需要交互或 Linux 工具时用；需要排队/审计的作业用 lab_job。
```

---

## 6. 故障排查

先按顺序排除：**网络 → SSH 认证 → host key → labd → MCP 配置 → 作业本身**。
不要从改 MCP 配置开始。

### F1 连不上 2222

```powershell
Test-NetConnection <LAB_HOST> -Port 2222 -InformationLevel Quiet
Test-NetConnection <LAB_HOST> -Port 22 -InformationLevel Quiet
tracert -d -h 10 <LAB_HOST>
```

| 结果 | 含义 | 处理 |
|---|---|---|
| 22 通、2222 不通 | WSL sshd/端口转发异常 | 找管理员 |
| 两个都不通、末跳全黑 | 主机不可达 | 找管理员/去机房 |
| 能 ping 网关但端口不通 | 主机防火墙 | 见 F2 |

### F2 防火墙/Clash TUN

Windows 防火墙里 **Block 优先于 Allow**。Clash Verge 的 TUN 可能留下
`verge-mihomo` 入站 Block 规则，把 SSH Allow 规则压掉。工作站有守护任务
`LAB-ClashSSHGuard` 自动处理；复发时让管理员看：

```powershell
Get-ScheduledTask -TaskName LAB-ClashSSHGuard | Select-Object TaskName, State
Get-Content C:\ProgramData\lab\logs\clash-ssh-guard.log -Tail 5
```

### F3 `Permission denied (publickey)`

| 可能 | 检查 |
|---|---|
| 公钥没装上 | 管理员看 `authorized_keys` 有没有你那一行 |
| 用错 key | 命令有没有 `-i` 指向 `lab_ed25519` |
| 用户名错 | `LAB_USER` 是不是你的 Linux 用户名 |
| 私钥权限不对 | Linux/macOS `chmod 600`；Windows 用 `icacls` 修 |

Windows 权限修复（只在报 `Bad permissions` 时）：

```powershell
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /inheritance:r
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /grant:r "$env:USERNAME:F"
```

### F4 `Host key verification failed`

第一次连接没写 `known_hosts`。先核对指纹，再：

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o StrictHostKeyChecking=accept-new `
    <LAB_USER>@<LAB_HOST> "echo HOSTKEY_OK"
```

工作站重装/换机后，先找管理员核对新指纹，再 `ssh-keygen -R "[<LAB_HOST>]:2222"`。
不要用 `StrictHostKeyChecking=no` 绕过。

### F5 客户端看不到 `lab` 工具

1. 先跑本地 stdio 自测（见手册 §7）——自测不过，客户端怎么配都没用；
2. 自测过了但没有：配置语法/路径错，或**没重启客户端**；
3. Codex 报 `timed out awaiting tools/list after 30s`：确认 `lab_mcp.py` ≥ 0.3.0
   （当前 0.6.1）；
4. 只看到 7 个工具、没有 `lab_ssh`/`lab_shell`：检查是否设了
   `LAB_DISABLE_SSH=1`；
5. 仍不通：临时设 `LAB_MCP_DEBUG=<日志路径>` 抓 JSON-RPC 帧，复现后移除。

### F6 `labd 调用失败` / `No such file or directory`

- `LAB_REMOTE_CLIENT` 是否是 `/opt/lab/bin/labd-client`；
- 工作站 `labd` 是否在运行（管理员：`systemctl status labd labd-exec-tcp`）；
- 手动跑一次 `labd-client --call hello '{}'` 验证。

### F7 策略拒绝

| 消息 | 原因 | 处理 |
|---|---|---|
| `cwd 不在允许的根目录` | 用了 `/tmp`、`C:\Users\...` 等 | 改用 `<DATA_ROOT_WIN>\<你>\...` |
| `python 解释器必须位于 ...` | `argv[0]` 不是允许的 Python | 用 base 或已授权 conda 环境 |
| `MATLAB 需要管理员 Windows 账户的许可证` | 成员提交 `kind=matlab` | 用 `labctl run matlab` |
| `shell 作业仅管理员可用` | 提交 `kind=shell` | 用 python 脚本 |
| `kind 'container' 不允许` | container 已移除 | 用 python |
| `resources 超出范围` | cpu/mem/gpu 超限 | 按 §2.3 调整 |
| `timeout_sec 超出允许范围` | >72h 或 ≤0 | 调整或拆任务 |

### F8 作业一直 `queued`

- `lab_workstation` 看 `workers` 是否为空/心跳是否过期；
- 前面有长作业占着唯一执行器（`max_jobs=1`，作业串行）；
- 执行器掉线（管理员看 `LAB-Executor` 与 `C:\ProgramData\lab\logs`）；
- 磁盘满/环境缺失也可能导致执行器异常。

### F9 作业立刻 `failed`

先看 `lab_job logs`：

| 日志 | 原因 |
|---|---|
| `can't open file ...` | 脚本路径错/文件不存在 |
| `No module named ...` | 用了错误的 Python/conda 环境 |
| `Access is denied` | `labrunner` 没有该文件/目录 ACL |
| 无输出且立刻失败 | `argv[0]`/`cwd` 不存在，或解释器不可执行 |

### F10 中文乱码

- MCP 传输是 UTF-8；确保客户端/终端不是 GBK 强制解码；
- `lab_exec` 和经 MCP 提交的 `kind=python` 作业默认注入
  `PYTHONIOENCODING=utf-8`（显式 `env` 会覆盖）；
- 用 `lab_job` 之外的通道（`labctl`）提交时，自己设 `PYTHONUTF8=1`；
- 脚本里显式 `encoding="utf-8"`。

### F11 MCP 卡住/超时

- 每次工具调用有超时：`lab_exec` 默认 60s（可到 300s）、提交 120s、
  用量 180s、普通 60s；
- `lab_exec` 的 `wait_sec` 到期会返回 `job_id`，不是失败；继续用 `lab_job get`；
- SSH `ConnectTimeout=10`；`lab_put`/`lab_get` 单文件默认 ≤8MB；
- 网络抖动时重启客户端；不要并发大量 `lab_job` 调用；
- 长作业不要用 MCP 阻塞等待，改用轮询 `get`。

### F12 `lab_usage` 很慢/为空

- `scan=false` 只读缓存，可能为空；
- `scan=true` 现场扫描，慢是正常的；不要频繁扫；
- 超时 180s；大目录让管理员在终端跑。

---

## 7. FAQ

**Q1：为什么不能把私钥发给管理员，让他帮我配？**
私钥就是你的身份。发出去后，任何拿到文件的人都能以你的身份登录，出了事无法归因。
只发 `.pub`。

**Q2：key 有 passphrase，MCP 提示认证失败？**
MCP 固定 `-i` + `BatchMode=yes` + `IdentitiesOnly=yes`，不会弹口令，也不读 ssh-agent。
重新生成一把**无口令**专用 key，让管理员换掉旧公钥。

**Q3：为什么建议先手动 `ssh` 一次？**
第一次要确认 host key；MCP 不会替你确认。先手动连一次并核对指纹。

**Q4：能用 `publicuser` 吗？**
不能用于个人任务。共享账户无法审计到人，也不适用一人一钥；它只用于运维/应急。

**Q5：为什么 MATLAB 不能走 MCP？**
许可证绑定管理员交互账户，在 `labrunner` 下会无输出挂起。用 `labctl run matlab`。

**Q6：为什么我的 conda 环境跑不了？**
执行器以 `labrunner` 运行，只有管理员给过 ACL 的环境可读。先 `labctl envs`，
缺环境找管理员；不要自己改 ACL。

**Q7：为什么作业一直排队？**
当前单执行器 `max_jobs=1`，作业串行；前面有长作业就会等。用 `lab_workstation`
看 `current` 和 `last_heartbeat`。

**Q8：MCP 会把我的本地文件传到工作站吗？**
不会。它只发送 JSON 作业参数；作业只能读工作站上已有的路径。

**Q9：作业参数里的秘密会泄露吗？**
会入库/审计，可能进日志。不要把密码/token 放 `argv`/`env`/`project_id`。

**Q10：MCP 能恢复误删文件吗？**
当前不能。`lab_recover` 未排期；先找管理员，别继续写盘。

**Q11：MCP 能反向唤醒我的 agent 吗？**
当前没有这个能力，也未排期。

**Q12：MCP 会拦截我本机的 `rm` 吗？**
不会。它只检查提交到 `labd` 的作业；本机动作拦截不做（遵循自由、最少约束）。

**Q13：能把 `labadmin` 密码放进 MCP 配置吗？**
绝对不行。管理员凭据只留在工作站；MCP 不内置、不分发管理员账户。

**Q14：我有多台设备怎么办？**
每台设备一把 key，不同 label；丢一台只吊销那一把。不要复制私钥。

**Q15：配置可以给同组其他人用吗？**
不行。`LAB_USER`/`LAB_KEY` 代表你本人；共用等于共用身份。

---

## 附录 A：路径与变量速查

| 目标 | 值 |
|---|---|
| 个人工作区（Windows） | `<LAB_WORKSPACE>`（安装器写出） |
| 个人工作区（WSL） | `<DATA_ROOT>/<你>` |
| 公共区 | `<DATA_ROOT_WIN>\Public` / `<DATA_ROOT>/Public` |
| Python base | `<PYTHON_BASE>` |
| Conda envs | `<CONDA_ENVS>\<name>\python.exe` |
| MCP 脚本推荐位置 | `%LOCALAPPDATA%\lab-mcp\lab_mcp.py` |
| 私钥 | `%USERPROFILE%\.ssh\lab_ed25519` |
| 公钥 | `%USERPROFILE%\.ssh\lab_ed25519.pub` |
| 远端 RPC 客户端 | `/opt/lab/bin/labd-client` |

环境变量（完整说明见 [`../lab-mcp/README.md`](../lab-mcp/README.md)）：

| 变量 | 必填 | 说明 |
|---|---|---|
| `LAB_HOST` | 是 | 工作站地址 |
| `LAB_USER` | 是 | 你的 Linux 用户名 |
| `LAB_KEY` | 是 | 私钥路径 |
| `LAB_PORT` | 否 | 默认 `2222` |
| `LAB_REMOTE_CLIENT` | 否 | 默认 `/opt/lab/bin/labd-client` |
| `LAB_WORKSPACE` | 否 | 个人工作区（工作站 Windows 路径）；省略时 `lab_job`/`lab_exec` 的 `cwd` 必须显式给 |
| `LAB_PYTHON` | 否 | `lab_exec.code` 的解释器；不设时从 `labd status.python_base` 取 |
| `LAB_DISABLE_SSH` | 否 | 设为 `1` 关闭 `lab_ssh`/`lab_shell`（默认开启） |
| `LAB_XFER_MB` | 否 | `lab_put`/`lab_get` 单文件上限，默认 8，范围 1–64 |
| `LAB_SSH` | 否 | 自定义 ssh 可执行文件 |
| `LAB_MCP_DEBUG` | 否 | JSON-RPC 帧日志路径（排错用） |

## 附录 B：命令速查

```powershell
# 生成 key
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"

# 看指纹
ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"

# 裸 SSH
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "echo LAB_OK; id"

# labd 自检
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "/opt/lab/bin/labd-client --call hello '{}'"

# MCP 本地自检
@'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
'@ | py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py"

# 删除旧 host key（确认后）
ssh-keygen -R "[<LAB_HOST>]:2222"
```

## 附录 C：版本与更新

- 当前 `lab_mcp.py` 版本：`0.6.1`（`lab_mcp.py --version` 可查）；
- 更新：下载新 Release（或换新 zip）→ 重跑 `lab-mcp/install.ps1` / `install.sh` → 重启客户端；
- 旧文件会备份成 `.bak-<时间戳>`；
- 0.3.0：`initialize` 带工作区说明；`lab_job` 省略 `cwd` 时默认用 `LAB_WORKSPACE`；
- 0.4.0：新增 `lab_exec`（同步短作业）、`lab_put`/`lab_get`（工作区小文件）、
  可选 `lab_ssh`；`labd status` 增加 `python_base`；
- 0.5.0：`lab_ssh` 默认开启，新增 `lab_shell`（tmux 会话）；安装器写
  `~/.ssh/config` 的 `Host lab`；`LAB_DISABLE_SSH=1` 可回到纯 labd 模式；
- 0.6.0：`lab_exec` 新增 `win_argv`，以 `labrunner` 非管理员运行 Windows 命令；
  文档补充 Python 包装到工作区、便携软件与机器级安装的边界；
- 0.6.1：`initialize.instructions` 增加 GUI/COM 边界（SolidWorks 等需交互式会话，
  `labrunner` session 0 不可用）；补充 interactive worker 的用法；
- 工具 schema 变更会升 minor 并在组内公告；不要回滚到来源不明的旧包。

## 附录 D：客户端配置模板

安装器生成的 `mcp-config.json` 是通用 `mcpServers` 结构；不同客户端的放置方式如下。
`<lab_mcp.py 路径>` 用安装器打印的绝对路径；`env` 里安装器写出的变量原样复制
（通常是 6 个；没有 `LAB_WORKSPACE` 时是 5 个）。`LAB_DISABLE_SSH` / `LAB_PYTHON` /
`LAB_XFER_MB` 是可选变量，按需手动加。

### Codex（TOML）

`%USERPROFILE%\.codex\config.toml`：

```toml
[mcp_servers.lab]
command = "py"
args = ["-3", '<lab_mcp.py 路径>']

[mcp_servers.lab.env]
LAB_HOST = "<LAB_HOST>"
LAB_PORT = "2222"
LAB_USER = "<LAB_USER>"
LAB_KEY = '<私钥路径>'
LAB_REMOTE_CLIENT = "/opt/lab/bin/labd-client"
LAB_WORKSPACE = '<DATA_ROOT_WIN>\<LAB_USER>'
```

TOML 里 Windows 路径用**单引号字面量**，避免 `\` 被当转义；也可以全用正斜杠。

### Claude Code（JSON）

项目根 `.mcp.json`：

```json
{
  "mcpServers": {
    "lab": {
      "command": "py",
      "args": ["-3", "C:\\Users\\<你>\\AppData\\Local\\lab-mcp\\lab_mcp.py"],
      "env": {
        "LAB_HOST": "<LAB_HOST>",
        "LAB_PORT": "2222",
        "LAB_USER": "<LAB_USER>",
        "LAB_KEY": "C:\\Users\\<你>\\.ssh\\lab_ed25519",
        "LAB_REMOTE_CLIENT": "/opt/lab/bin/labd-client",
        "LAB_WORKSPACE": "<DATA_ROOT_WIN>\\<LAB_USER>"
      }
    }
  }
}
```

### ZCode（JSON）

`%USERPROFILE%\.zcode\cli\config.json`，合并进已有 `mcp.servers`：

```json
{
  "mcp": {
    "servers": {
      "lab": {
        "command": "py",
        "args": ["-3", "C:\\Users\\<你>\\AppData\\Local\\lab-mcp\\lab_mcp.py"],
        "env": {
          "LAB_HOST": "<LAB_HOST>",
          "LAB_PORT": "2222",
          "LAB_USER": "<LAB_USER>",
          "LAB_KEY": "C:\\Users\\<你>\\.ssh\\lab_ed25519",
          "LAB_REMOTE_CLIENT": "/opt/lab/bin/labd-client",
          "LAB_WORKSPACE": "<DATA_ROOT_WIN>\\<LAB_USER>"
        }
      }
    }
  }
}
```

改完**重启客户端**；旧对话不会重新加载工具。

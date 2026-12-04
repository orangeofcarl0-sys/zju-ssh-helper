# lab-mcp

工作站 `labd` 的 **stdio MCP server**。纯 Python 标准库，无第三方依赖；把
`lab_workstation` / `lab_plan` / `lab_job` / `lab_exec` / `lab_usage` /
`lab_put` / `lab_get`（可选 `lab_ssh`）暴露给 Codex、ZCode、Claude 等 MCP 客户端。

> **这个目录本身不含任何工作站地址、账户或密钥。** 连接身份全部由环境变量注入，
> 所以它可以作为普通公开工具分发。
>
> 组员安装步骤见 [`../docs/MCP-ONBOARDING-MANUAL.md`](../docs/MCP-ONBOARDING-MANUAL.md)；
> 工具/字段/排错见 [`../docs/MCP-MEMBER-GUIDE.md`](../docs/MCP-MEMBER-GUIDE.md)。

---

## 依赖

- Python **3.9+**（Windows 用 `py -3`，macOS/Linux 用 `python3`；实测 3.11）
- 系统 OpenSSH 客户端（`ssh` / `ssh.exe`）
- 一个能登录工作站的 Linux 账户，以及对应的私钥
- 工作站上已安装 `labd` 与 `/opt/lab/bin/labd-client`

---

## 环境变量

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `LAB_HOST` | **是** | — | 工作站地址 |
| `LAB_USER` | **是** | — | 你的 Linux 用户名 |
| `LAB_KEY` | **是** | — | 私钥**路径**（不是私钥内容） |
| `LAB_PORT` | 否 | `2222` | SSH 端口 |
| `LAB_REMOTE_CLIENT` | 否 | `/opt/lab/bin/labd-client` | 远端 RPC 客户端 |
| `LAB_WORKSPACE` | 否 | 空 | 工作站上的 Windows 工作区路径；设置后 `lab_job`/`lab_exec` 省略 `cwd` 时默认用它 |
| `LAB_PYTHON` | 否 | 自动 | `lab_exec.code` 用的 Python 解释器；不设时从 `labd status.python_base` 取 |
| `LAB_DISABLE_SSH` | 否 | 空 | 设为 `1` 关闭 `lab_ssh`/`lab_shell`，只保留 labd 工具 |
| `LAB_ALLOW_SSH` | 否 | 空 | 旧版开关；仅 `0/false/no/off` 会关闭直连，保留兼容 |
| `LAB_XFER_MB` | 否 | `8` | `lab_put`/`lab_get` 单文件上限，1–64 |
| `LAB_SSH` | 否 | 自动 | 自定义 ssh 可执行文件；Windows 优先用系统 OpenSSH |
| `LAB_MCP_DEBUG` | 否 | 空 | 设为文件路径时记录 JSON-RPC 帧（排错用，含路径） |

缺少必填项时，`lab_mcp.py` 直接退出（exit 3）并提示运行安装器。
`LAB_WORKSPACE` 可选；不设置时行为与旧版一致，`job.cwd` 必须显式提供。
`--version` 不需要环境变量：

```bash
python3 lab_mcp.py --version
# {"name": "lab-mcp", "version": "0.6.0"}
```

---

## 安装器

从 GitHub Releases 下载 `lab-mcp-0.6.0.zip`（或完整包），解压后进入 `lab-mcp/`。
组员还需要 `group/config.local.json`（管理员私下发；`group-<ver>.zip` 已内置）。

安装器默认读 `lab-mcp/` **上一级**的 `group/`，所以解压后的布局必须是：

```text
<解压目录>\
├─ lab-mcp\                  ← 在这里运行安装器
└─ group\config.local.json   ← 与 lab-mcp 平级
```

放成 `lab-mcp\group\` 会报 `config not found`；也可以用 `-Config` / `--config`
直接指定配置路径。

`install.ps1`（Windows）和 `install.sh`（macOS/Linux）会：

1. 读取连接配置（默认 `../group/config.local.json`，可用 `-Config` / `--config` 指定）；
2. 用 `SHA256SUMS.txt` 校验 `lab_mcp.py`；
3. 复制到本机可写目录并备份旧文件；
4. 生成 `mcp-config.json`（可直接合并进 MCP 客户端）；
5. 在 `~/.ssh/config` 写入/更新 `Host lab`（`-SshHost` / `--ssh-host` 可改名，
   `-NoSshConfig` / `--no-ssh-config` 可跳过）；已有未托管的同名 Host 会中止；
6. 可选 `-Test` / `--test` 直接跑一次 `hello`（要求已预置 `known_hosts`）。

写完后可以直接 `ssh lab "hostname; pwd"`，也可以让 agent 用这个别名跑
`scp`/`rsync`/`tar`。安装器只管理自己那一段（`# >>> lab-mcp managed >>>`），
不会覆盖你已有的 SSH 配置。

工作区是可选的：安装器读取配置里的 `workspace_root`，按 `-User` 派生
`<workspace_root>\<用户名>`；也可以用 `-Workspace` / `--workspace` 显式覆盖。
只有非空时才写进 `mcp-config.json` 的 `LAB_WORKSPACE`。

### Windows

```powershell
cd <解压目录>\lab-mcp
.\install.ps1 -User <LAB_USER>
# 工作区不在 workspace_root\<User> 时显式指定：
.\install.ps1 -User <LAB_USER> -Workspace "<DATA_ROOT_WIN>\<LAB_USER>"
```

默认装到 `%LOCALAPPDATA%\lab-mcp\lab_mcp.py`，配置写到同目录 `mcp-config.json`。
私钥默认 `%USERPROFILE%\.ssh\lab_ed25519`，可用 `-Key` 指定。

执行策略禁止脚本时：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -User <LAB_USER>
```

### macOS / Linux

```bash
cd <解压目录>/lab-mcp
bash install.sh --user <LAB_USER>
# 工作区不在 workspace_root/<User> 时显式指定：
bash install.sh --user <LAB_USER> --workspace '<DATA_ROOT_WIN>\<LAB_USER>'
```

默认装到 `${XDG_DATA_HOME:-$HOME/.local/share}/lab-mcp/`。

> zip 在 Windows 上打包可能丢失 Unix 执行位；用 `bash install.sh` 可避免
> `Permission denied`（或在解压目录 `chmod +x install.sh`）。

### 验证安装

```powershell
py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" --version
# {"name": "lab-mcp", "version": "0.6.0"}
```

`-DryRun` / `--dry-run` 只打印将写入的配置，不落盘。

### 没有组内配置时

公开使用时不需要 `group/`：自己写一个 JSON：

```json
{ "lab_host": "<LAB_HOST>", "lab_port": 2222, "remote_client": "/opt/lab/bin/labd-client", "workspace_root": "" }
```

`workspace_root` 可选；留空表示不设默认工作区，作业仍需显式 `cwd`。
然后 `-Config <你的.json>` / `--config <你的.json>`。

---

## 手动运行 / MCP 配置

生成后的 `mcp-config.json` 形如：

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

把 `mcpServers` 块合并进客户端配置，重启客户端。macOS/Linux 的 `command` 是
`python3`，`args` 只有脚本路径。

手动跑（stdio，每行一个 JSON-RPC）：

```powershell
$env:LAB_HOST='<LAB_HOST>'; $env:LAB_USER='<LAB_USER>'
$env:LAB_KEY="$env:USERPROFILE\.ssh\lab_ed25519"
$env:LAB_WORKSPACE='<DATA_ROOT_WIN>\<LAB_USER>'
'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | py -3 .\lab_mcp.py
```

---

## 工具

| 工具 | 作用 | 通道 |
|---|---|---|
| `lab_workstation` | 队列、执行器、GPU、磁盘状态 | labd |
| `lab_plan` | 本机还是工作站执行（含 RPC `assess`） | labd |
| `lab_job` | `submit` / `list` / `get` / `logs` / `cancel` | labd |
| `lab_exec` | 同步执行短作业（Python 或 Windows 命令），直接返回退出码与输出 | labd |
| `lab_usage` | 成员/项目用量与磁盘余量 | labd |
| `lab_put` | 把 ≤8MB 的小文件写入个人工作区 | SSH |
| `lab_get` | 读回个人工作区内的小文件 | SSH |
| `lab_ssh` | 一次性原生命令（默认开启） | SSH |
| `lab_shell` | tmux 持久会话：`open/send/read/list/close`（默认开启） | SSH |

`lab_exec` 是 `lab_job submit` + `job.wait` + `job.logs` 的封装：仍然走 labd 的
策略、队列、超时和审计，只是默认 `class=interactive`、`timeout_sec=60`，
并在 `wait_sec` 内直接把结果返回。`code`（Python 源码，≤4000 字符）、`argv`
（Python 解释器）、`win_argv`（Windows 命令）三选一；长脚本先用 `lab_put`
写成 `.py`，再用 `argv` 运行。

`win_argv` 以 `labrunner` **非管理员**身份运行，适合 `cmd.exe`、`powershell.exe`、
`nvidia-smi.exe` 和便携 CLI；没有 GUI/UAC，机器级安装仍然要找管理员：

```json
{"win_argv": ["cmd.exe", "/c", "ver"]}
```

`lab_put` / `lab_get` / `lab_ssh` / `lab_shell` 不经 labd：它们用成员自己的
Linux 账户直连 SSH。`lab_put`/`lab_get` 只允许 `LAB_WORKSPACE` 下的路径
（防误写，不是安全边界）；`lab_ssh` 和 `lab_shell` 默认开启，等价于把成员
shell 交给模型。只要 labd 工具、不要直连时：

```json
"env": { "LAB_DISABLE_SSH": "1" }
```

`lab_shell` 用 tmux 保活：`open` 建会话，`send` 输入，`read` 取输出，
`close` 关闭。会话名自动加 `lab-` 前缀，不会碰你自己的 tmux 会话。
它是交互式/长任务通道，不适合需要排队和资源记账的批处理。

字段、限制、错误码见 [`../docs/MCP-MEMBER-GUIDE.md`](../docs/MCP-MEMBER-GUIDE.md) §2。

---

## 安全

- 私钥只在本机；`LAB_KEY` 是路径，不是内容。
- 不要把私钥、密码、生成的 `mcp-config.json` 提交到仓库。
- 安装器只从本目录复制代码；校验和不匹配会中止。
- 不要在全员可写的共享目录直接运行 MCP server（供应链风险），先复制到本机目录。
- MCP 不读 ssh-agent：`BatchMode=yes` + `IdentitiesOnly=yes`；带口令的 key 会认证失败。
- `lab_put`/`lab_get`/`lab_ssh`/`lab_shell` 不经过 labd 审计；
  `lab_ssh`/`lab_shell` 默认开启，模型可在成员 Linux 账户执行任意命令
  （包括跨成员 0777 目录）。要收紧时在 MCP env 里设 `LAB_DISABLE_SSH=1`。
- 直连通道适合交互/探索；长作业仍建议走 `lab_job`，保留排队、超时和审计。

---

## 测试

```bash
cd lab-mcp
python -m unittest discover -s tests -v
```

测试覆盖 `initialize`（工作区/直连说明）、`tools/list`（9 个默认工具、
`LAB_DISABLE_SSH` 开关、`job` schema）、`--version`、缺 env、
`lab_job submit` 的默认 `cwd`/`project_id` 注入与显式值优先级，
`lab_exec`（含 `win_argv` 包装）、`lab_put`/`lab_get`/`lab_ssh` 的参数与路径边界，
以及 `lab_shell` 的 open/send/read/list/close 与会话名校验。

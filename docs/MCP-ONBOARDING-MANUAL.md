# 组员接入手册：从零到第一次远程作业

> **当前开户流程**　账号申请与开通以邮件自助流程为准：先请管理员登记发件邮箱，再发送 `[lab-enroll] 新账号`（或 `[lab-enroll] 新增设备`）邮件，按一次性邀请回信运行 `lab_enroll.py`。完整步骤和实机截图见 [`WORKSTATION-HANDBOOK.md` 第 17 页](WORKSTATION-HANDBOOK.md#p17)。本文后续的客户端安装、配置和验证步骤仍适用；其中旧的人工生成密钥、提交公钥和手工领取组内包的步骤已由登记脚本自动完成。
>
> **受众**：第一次接触工作站的同学。
> **目标**：30 分钟内让 agent（Codex / ZCode / Claude Code）看到工作站状态，并提交一个真实作业。
> **前置**：你已经拿到个人 Linux 账户（不是共享账户，也不是管理员账户）。
>
> **配套**：
> 3 分钟速览 [`MCP-QUICKSTART.md`](MCP-QUICKSTART.md) ·
> 字段/排错参考 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) ·
> 身份协定 [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md) ·
> 管理员开户 [`MCP-ADMIN-RUNBOOK.md`](MCP-ADMIN-RUNBOOK.md)。
>
> **不想照着做？** 把 [`ONBOARDING-PROMPT.md`](ONBOARDING-PROMPT.md) 里的 prompt
> 粘给你的 agent，它会按同样的步骤执行并给你验收表。
>
> **最后核对**：2026-12-02（`lab-mcp 0.6.1` / `labd 0.1.0`）。

---

## 0. 你要搭的东西

```text
你的笔记本                                工作站 <WORKSTATION>
┌──────────────────────────┐              ┌────────────────────────────────┐
│ Codex / ZCode / Claude    │              │ Windows                        │
│   └ lab-mcp (Python) ─────┼──ssh 2222───►│   :2222 → WSL sshd             │
│                          │              │ WSL                            │
│ 你的私钥 lab_ed25519      │              │   /opt/lab/bin/labd-client     │
│ （只在你自己的电脑上）     │              │   labd（队列/策略/审计）        │
└──────────────────────────┘              │   labd-exec-tcp → labrunner    │
                                          │        → Python / MATLAB       │
                                          └────────────────────────────────┘
```

四句话：

1. **私钥永远不离开你的电脑**；MCP 配置里只写它的**路径**。
2. 你连的是 **2222**（WSL sshd），不是 22（Windows sshd）。
3. 作业在 **Windows** 侧由 `labrunner` 执行，所以作业路径写 **Windows 路径**。
4. 默认有 9 个工具，其中 `lab_ssh`/`lab_shell` 可直接在你的 Linux 账户执行命令；
   需要收紧时设 `LAB_DISABLE_SSH=1`，只保留 7 个 labd 工具。

| 工具 | 作用 | 什么时候用 |
|---|---|---|
| `lab_workstation` | 队列 / 执行器 / GPU / 磁盘 | 每次提交前 |
| `lab_plan` | 本机还是远端 | 任务较重、拿不准时 |
| `lab_job` | 提交 / 查询 / 日志 / 取消 | 长任务 |
| `lab_exec` | 同步跑短作业（Python 或 Windows 命令） | 看目录、读文件、几十秒内的小脚本/命令 |
| `lab_usage` | 用量与磁盘 | 偶尔看，`scan=true` 很慢 |
| `lab_put` / `lab_get` | 工作区内小文件读写（≤8MB） | 传脚本/配置/小结果 |
| `lab_ssh` | 一次性原生命令 | **默认开启**；`LAB_DISABLE_SSH=1` 可关 |
| `lab_shell` | tmux 持久会话 | 交互式命令、REPL、断线后继续跑 |

---

## 1. 前置条件（5 项）

在 **PowerShell** 里执行，期望输出写在下面。

### 1.1 有 ssh

```powershell
ssh -V
```

能打印版本即可。没有的话：设置 → 系统 → 可选功能 → 添加 → **OpenSSH 客户端**。

### 1.2 有 Python 3.9+

```powershell
py -3 --version
```

`py` 不是命令时，用 `python --version`，并把后面的 `py -3` 换成 Python 绝对路径。

### 1.3 能连到工作站

```powershell
Test-NetConnection <LAB_HOST> -Port 2222 -InformationLevel Quiet
```

期望 `True`。`False` 或卡住：见 §10 F1。

> 校外/校园无线连不上时，先拨 RVPN（aTrust），拿到校园网地址后重试。

### 1.4 知道自己的 Linux 用户名

找管理员确认，形如 `<LAB_USER>`。**不是** Windows 账户名，也**不是**管理员账户。

### 1.5 拿到工具与连接配置

正常使用**不需要 clone 仓库**。按你手里有的东西二选一：

**路线 B：管理员发了 `group-<ver>.zip`**

解压到独立目录（不要放共享盘、网盘同步目录），应看到：

```text
<解压目录>\
├─ lab-mcp\
├─ group\config.local.json      ← 真实连接参数，已内置
├─ docs\
└─ README.txt
```

配置已经带好；按 §2–§5 生成密钥、登记并验证连通性，再到 §6 安装。

**路线 A：从公开 Release 下载**

1. 打开 [Releases](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest)；
2. 下载完整包 `zju-ssh-helper-vYYYY.MM.DD.zip`（含 `lab-mcp/` 和 `docs/`），
   或只下载 `lab-mcp-0.6.1.zip`；
3. 解压到独立目录；
4. 向管理员私下要 `config.local.json`，放到与 `lab-mcp/` **平级**的 `group/`：

```text
<解压目录>\
├─ lab-mcp\
└─ group\config.local.json
```

> 是 `<解压目录>\group\`，不是 `lab-mcp\group\`。放错位置安装器会报
> `config not found`。

两条路线的资产清单、下载校验、更新方式和安装期报错见
[`RELEASES.md`](RELEASES.md)。下一步从 §2 生成密钥开始；安装本身在 §6。

### 1.6 邮件自助申请（仅限管理员已加入名册的邮箱）

如果管理员已把你的发件邮箱加入站侧名册，可以不走人工往返：用该邮箱向管理员公布的
工作站邮箱发送主题为 `[lab-enroll] 新账号` 的邮件，正文按行写：

```text
姓名：<姓名>
学号/工号：<学号或工号>
用户名：<期望的 Linux 用户名>
设备：<设备名>
用途：<用途，可省略>
```

站侧核对名册与模板后会自动回复一次性邀请；收到后按回信里的命令运行 `lab_enroll.py`
完成建号、登记公钥、准备个人工作区并获取组内包，再按[第 9 页第三步](WORKSTATION-HANDBOOK.md#p9)继续。已有账号新增设备时主题用
`[lab-enroll] 新增设备`。未列入名册或格式不符的邮件只进入待办，不会自动开通。
完整步骤与实机截图见 [`WORKSTATION-HANDBOOK.md` 第 17 页](WORKSTATION-HANDBOOK.md#p17)。

---

## 2. 生成专用密钥（只做一次）

```powershell
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
```

- 提示 `Enter passphrase` 时**直接回车**（空口令）。MCP 以 `BatchMode=yes` 运行，
  不会弹口令框；设了口令反而连不上。
- 提示 `Overwrite (y/n)?` 说明路径已有密钥——**停下来**，先确认是不是你之前生成的。
- 生成两个文件：

```text
%USERPROFILE%\.ssh\lab_ed25519        ← 私钥，永不外发
%USERPROFILE%\.ssh\lab_ed25519.pub    ← 公钥，交给管理员
```

三条红线：

1. 私钥不进聊天、不进仓库、不进共享盘、不贴给 agent。
2. 一台设备一把钥匙；换电脑重新生成，旧的告诉管理员吊销。
3. 不要把 `.ssh` 整个目录打包发人。

---

## 3. 登记公钥（你交，管理员装）

### 3.1 打印指纹

```powershell
ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"
```

把 `SHA256:` 后面那串记下来，稍后要和管理员核对。

### 3.2 交给管理员

把 **`.pub` 文件**发给管理员，并**换一个渠道**（当面/语音/群里 @）念出指纹的**前 8 位**。
只发 `.pub`，不发私钥。

### 3.3 管理员登记后

管理员会把公钥写进你的 Linux 账户。你不要自己改工作站上的 `authorized_keys`，
也不要把私钥发给任何人。登记完成后你应拿到：

- Linux 用户名 `<LAB_USER>`；
- 主机 `<LAB_HOST>`、端口 `2222`；
- 主机指纹的前 8 位（用于 §4 核对）；
- 连接配置 `config.local.json`（或 group zip）。

---

## 4. 预置 known_hosts（最容易被跳过）

### 4.1 为什么必须先做

`lab_mcp.py` 调用 ssh 时带 `BatchMode=yes`。首次连接时 ssh 想问你「是否信任这台主机」，
但 BatchMode **禁止任何交互**，于是直接失败：

```text
Host key verification failed.
```

MCP 只会把它包装成一句 `labd 调用失败`，看起来像服务挂了。实际原因只是
`known_hosts` 是空的。

### 4.2 先核对指纹

```powershell
ssh-keyscan -p 2222 -t ed25519 <LAB_HOST> 2>$null | ssh-keygen -lf -
```

期望形如：

```text
256 SHA256:<HOST_FINGERPRINT> [<LAB_HOST>]:2222 (ED25519)
```

**拿这串指纹去问管理员**（或对照组内公告）确认真实值。**不要直接 trust on first use。**

### 4.3 确认后写入 known_hosts

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o StrictHostKeyChecking=accept-new `
    <LAB_USER>@<LAB_HOST> "echo HOSTKEY_OK"
```

`accept-new` 的意思是：第一次连接自动接受并写入；之后指纹变了就拒绝。
这样就补上了 MCP 缺的那一步。

---

## 5. 裸 SSH 验证（MCP 之前必须过）

### 5.1 认证

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "echo LAB_OK; id"
```

期望：

```text
LAB_OK
uid=<uid>(<LAB_USER>) gid=<gid>(<LAB_USER>) groups=...
```

要点：

- `BatchMode=yes` 是故意的——MCP 就这么连；这里不通，MCP 一定不通。
- `IdentitiesOnly=yes` 是故意的——强迫 ssh 只用这一把钥匙，避免 ssh-agent 干扰。
- `Permission denied (publickey)` → 公钥没装上，回 §3。
- `Host key verification failed` → §4 没做。

### 5.2 labd

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "/opt/lab/bin/labd-client --call hello '{}'"
```

期望 JSON 含（uid 为示例值）：

```json
{"ok": true, "uid": 1234, "server": "labd", "version": "0.1.0"}
```

**这两步不过，不要往下配 MCP。** 先解决网络和认证。

---

## 6. 安装 lab-mcp

先确认目录层级——安装器默认读 `lab-mcp/` **上一级**的 `group/`：

```text
<解压目录>\
├─ lab-mcp\
└─ group\config.local.json
```

Windows：

```powershell
cd <解压目录>\lab-mcp
.\install.ps1 -User <LAB_USER>
```

提示“无法加载文件……禁止运行脚本”时：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -User <LAB_USER>
```

macOS / Linux：

```bash
cd <解压目录>/lab-mcp
bash install.sh --user <LAB_USER>
```

安装器会：

1. 读取 `../group/config.local.json`（可用 `-Config` / `--config` 指定）；
2. 用 `SHA256SUMS.txt` 校验 `lab_mcp.py`；
3. 复制到 `%LOCALAPPDATA%\lab-mcp\lab_mcp.py`（macOS/Linux 是
   `${XDG_DATA_HOME:-~/.local/share}/lab-mcp/`）；
4. 生成 `mcp-config.json`，含 host/port/user/key 路径；配置里有 `workspace_root`
   时还会派生 `LAB_WORKSPACE`（个人工作区）。没有 `workspace_root` 时可用
   `-Workspace` / `--workspace` 显式指定；
5. 在 `~/.ssh/config` 写一个 `Host lab` 块（`-SshHost` 改名，
   `-NoSshConfig` 跳过），之后可直接 `ssh lab`、`scp`、`rsync`。
   已有未托管的同名 Host 会中止，不会覆盖你的配置。

装完先验版本：

```powershell
py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" --version
```

应输出 `{"name": "lab-mcp", "version": "0.6.1"}`。低于 0.6.1 的包没有 GUI/COM
边界提示（SolidWorks 等需交互式会话）；0.6.0 已有 `lab_shell`/直连默认。
建议回 §1.5 换新版。

不要：

- 从 `<DATA_ROOT_WIN>\Public` 或任何全员可写目录直接运行；
- 从聊天窗口复制来历不明的 `lab_mcp.py`；
- 把它放在网盘自动同步目录。

`lab_mcp.py` 只用 Python 标准库，不需要 `pip install`。更新时下载新 Release（或换新 zip）
→ 重跑安装器 → **重启客户端**；旧文件会备份成 `.bak-<时间戳>`。分发细节和
安装期报错见 [`RELEASES.md`](RELEASES.md)。

---

## 7. 本地自测（不依赖客户端）

在 **PowerShell** 里设置当前窗口的环境变量：

```powershell
$env:LAB_HOST='<LAB_HOST>'
$env:LAB_PORT='2222'
$env:LAB_USER='<LAB_USER>'
$env:LAB_KEY="$env:USERPROFILE\.ssh\lab_ed25519"
$env:LAB_REMOTE_CLIENT='/opt/lab/bin/labd-client'
$env:LAB_WORKSPACE='<DATA_ROOT_WIN>\<LAB_USER>'
```

问工具列表：

```powershell
'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' |
  py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" |
  ConvertFrom-Json | ForEach-Object { $_.result.tools.name }
```

期望九行（设了 `LAB_DISABLE_SSH=1` 时只有前七个）：

```text
lab_workstation
lab_plan
lab_job
lab_usage
lab_exec
lab_put
lab_get
lab_ssh
lab_shell
```

再验证一次真实调用：

```powershell
'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"lab_workstation","arguments":{}}}' |
  py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" |
  ConvertFrom-Json | ForEach-Object { ($_.result.content[0].text | ConvertFrom-Json).workers[0].id }
```

期望：`<WORKSTATION>-labrunner`。

看到这个，说明 MCP → SSH → labd 整条链路是通的，剩下的只是客户端配置。

> **Git Bash 注意**：MSYS 会把 `LAB_REMOTE_CLIENT=/opt/lab/bin/labd-client` 改写成
> `C:/Program Files/Git/opt/...`，于是报 `No such file or directory`。加
> `MSYS2_ENV_CONV_EXCL='*'`，或干脆用 PowerShell。

---

## 8. 配置客户端

安装器生成的 `mcp-config.json` 是通用 `mcpServers` 结构。不同客户端的放置位置不同：

| 客户端 | 配置文件 | 顶层键 |
|---|---|---|
| Codex | `%USERPROFILE%\.codex\config.toml` | `[mcp_servers.lab]` |
| ZCode | `%USERPROFILE%\.zcode\cli\config.json` | `mcp.servers.lab` |
| Claude Code | 项目根 `.mcp.json` | `mcpServers.lab` |

通用原则：

- **合并**进已有配置，不要整文件覆盖；
- `command` / `args` 用安装器打印的值；
- `env` 里安装器写出的变量原样复制（通常是 6 个，没有 `LAB_WORKSPACE` 时 5 个）；
  `LAB_DISABLE_SSH` / `LAB_PYTHON` / `LAB_XFER_MB` 按需手动加；
- `LAB_KEY` 是**路径**，不是私钥内容；
- JSON 里反斜杠写两个（`\\`），TOML 里用单引号字面量或正斜杠；
- 改完**重启客户端**。

ZCode 的结构是：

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

Codex 桌面版也可以图形化添加：`Ctrl+,` → 搜 `MCP` → **MCP 服务器** →
**添加 → 添加 MCP 服务器**，名称 `lab`、类型 `STDIO`、命令/参数/环境变量按上面填。
保存后新建对话，应出现 `mcp__lab__lab_workstation` 等工具。

完整模板（Codex TOML / Claude `.mcp.json` / ZCode JSON）见
[`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) 附录 D。

---

## 9. 第一次对话与第一个作业

新建对话，对 agent 说：

> 调用 `lab_workstation`，告诉我队列、执行器、GPU 和磁盘余量。

期望返回一张表，且右侧「来源」出现 `lab`。

先跑一条**同步冒烟**（几秒出结果）：

> 用 `lab_exec` 跑 `print(12345)`，把退出码和输出原文报给我。

期望：`state=done`、`exit_code=0`、`output` 含 `12345`，`elapsed_sec` 约 2–5 秒。

再提交一个队列作业，确认异步链路：

> 用 `lab_job` 提交一个 python 作业：`kind=python`，
> `argv=["<PYTHON_BASE>","-c","print(12345)"]`，
> `cwd="<LAB_WORKSPACE>"`（可省略，默认就是个人工作区），`class=cpu`，`timeout_sec=60`，
> `resources={cpu_slots:1, mem_mb:512, gpu:0}`。
> 拿到 job_id 后用 get 和 logs 跟到结束，把退出码和日志原文报给我。

期望：`done`、退出码 0、日志 `12345`。

最后试一次小文件往返：

> 用 `lab_put` 在 `<LAB_WORKSPACE>\hello.txt` 写入 `hello`，
> 再用 `lab_get` 读回来；不要覆盖已有文件。

期望：`lab_put` 返回字节数，`lab_get` 返回 `text: "hello"`。

再试一次交互会话：

> 用 `lab_shell` 开一个会话，发送 `echo shell-ok`，读输出，然后关闭。

期望：`read` 的文本里有 `shell-ok`，`close` 返回 `closed: true`。

再试一条 Windows 命令：

> 用 `lab_exec` 的 `win_argv` 跑 `["cmd.exe","/c","ver"]`。

期望：`state=done`、`exit_code=0`、输出含 Windows 版本。

作业字段速查：

| 字段 | 说明 | 注意 |
|---|---|---|
| `kind` | 成员只用 `python` | `matlab`/`shell` 被拒绝；`container` 已移除 |
| `argv` | 命令 + 参数数组 | **Windows 路径**；`argv[0]` 必须是允许的 Python |
| `cwd` | 工作目录 | 可省略，默认 `LAB_WORKSPACE`；显式写时用 `<LAB_WORKSPACE>\<project>`，`/mnt/...` 打不开 |
| `project_id` | 项目名（可选） | 省略时按 cwd 推断：工作区下第一段目录名 |
| `class` | `cpu` / `gpu` / `batch` / `io` / `interactive` | 影响排队 |
| `timeout_sec` | 超时秒数 | 一定要设；超时杀整棵进程树 |
| `resources` | `cpu_slots` / `mem_mb` / `gpu` | 写真实值 |

MATLAB 是例外：许可证绑定管理员交互账户，成员不能用 `kind=matlab`。用：

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <LAB_USER>@<LAB_HOST> `
    "~/bin/labctl run matlab -- <你的 .m 文件>"
```

完整字段与限制见 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §2.3–§2.7 / §3。

---

## 10. 故障排查（Top 7）

完整 F1–F12 见 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §6。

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
| 能 ping 网关但端口不通 | 防火墙 | 见 F2 |

### F2 防火墙 / Clash TUN

Windows 防火墙 Block 优先于 Allow。Clash Verge 的 TUN 可能留下 `verge-mihomo`
Block 规则。工作站有 `LAB-ClashSSHGuard` 自动处理；复发时让管理员看任务和日志。

### F3 `Permission denied (publickey)`

核对 `LAB_USER`、`LAB_KEY`、公钥是否登记、私钥权限。Windows 权限修复见参考手册 F3。

### F4 `Host key verification failed`

§4 没做。先核对指纹，再 `accept-new`。

### F5 客户端看不到 `lab` 工具

1. 先跑 §7 本地自测；
2. 自测过了但没有：配置语法/路径错，或没重启客户端；
3. Codex 报 `timed out awaiting tools/list` → 版本低于 0.3.0（当前应使用 0.6.1）。

### F6 作业立刻 failed

先看 `lab_job logs`。常见原因：`argv[0]` 路径不存在、`cwd` 不存在、
`cwd` 不在允许范围、解释器没 ACL、超时太短。

### F7 策略拒绝 `cwd`

`cwd` 必须是 Windows 能打开的路径（`<LAB_WORKSPACE>\...` 或显式 `<DATA_ROOT_WIN>\...`）。
`/mnt/...` 是 WSL 视角，Windows 执行器会报 `directory name is invalid`。
别人的目录只告警，不拒绝。

---

## 11. 安全红线（四条）

1. **私钥不进 MCP 配置、聊天、仓库、共享盘。**
2. **不共用 key**；一台设备一把，丢了立刻告诉管理员吊销。
3. **不把密码/token/敏感数据写进 `argv` / `env` / `cwd`**——这些都会进审计库。
4. **不试图绕过策略**（改 `cwd`、伪造 `kind`、直接连执行器）。违规会被审计。

能力边界：

- MCP 不能 sudo、不能恢复误删；
- 文件只能读写个人工作区内 ≤8MB 的小文件（`lab_put`/`lab_get`）；大文件用
  `ssh lab` + `rsync`/`tar`，或 SSHFS 挂载；
- 作业跑在 Windows 的 `labrunner` 下，不是你的 WSL 用户；
- `lab_ssh`/`lab_shell` 默认开启，等价于把 Linux shell 交给模型；
  不需要时设 `LAB_DISABLE_SSH=1`；
- MATLAB 走 `labctl run matlab`。

---

## 12. 一页速查

```powershell
# 1 生成密钥（空口令）
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"

# 2 指纹
ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"

# 3 预置 known_hosts（先核对指纹！）
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o StrictHostKeyChecking=accept-new `
    <LAB_USER>@<LAB_HOST> "echo HOSTKEY_OK"

# 4 认证 + labd
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "echo LAB_OK; id"
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "/opt/lab/bin/labd-client --call hello '{}'"

# 5 安装
cd lab-mcp
.\install.ps1 -User <LAB_USER>

# 6 冒烟（对 agent 说）
#    用 lab_exec 跑 print(12345)
#    用 lab_put 写 hello.txt，再用 lab_get 读回
#    用 lab_shell 开会话、echo shell-ok、读输出、关闭

# 7 直连（安装器已写 Host lab）
ssh lab "hostname; pwd"
# Windows 文件夹：scp -r .\proj lab:"/mnt/d/<DATA_ROOT>/<LAB_USER>/"
# macOS/Linux：rsync -av ./proj/ lab:"/mnt/d/<DATA_ROOT>/<LAB_USER>/proj/"
```

配好之后，日常只需要对 agent 说一句：

> 看看工作站现在忙不忙。

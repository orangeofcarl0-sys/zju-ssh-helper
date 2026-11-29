# 组员接入手册：从零到第一次远程作业

> 面向：第一次接触本工作站的同学。
> 目标：**30 分钟内**让你的 agent（Codex / ZCode / Claude Code）能查看工作站状态并提交一个真实作业。
> 前置：你已经拿到个人 Linux 账户（不是 `publicuser`，不是 `a`）。
>
> 配套文档：
> 身份与密钥协定 [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)、
> 完整说明 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)、
> 网络方案调研 [`NETWORK-ACCESS-RESEARCH.md`](NETWORK-ACCESS-RESEARCH.md)。
>
> **不想照着做？** 把 [`ONBOARDING-PROMPT.md`](ONBOARDING-PROMPT.md) 里那段 prompt
> 粘给你的 agent，它会把下面这些步骤自己跑一遍，并给你一张验收表。

---

## 0. 先看这张图：你要搭的东西

```
你的笔记本                                工作站 <WORKSTATION>
┌──────────────────────────┐              ┌────────────────────────────────┐
│ Codex / ZCode / Claude    │              │ Windows                        │
│   └ lab-mcp (py) ──ssh────┼─────────────►│   :22  Windows sshd            │
│        :2222 端口转发 ────┼─────────────►│   :2222 → WSL sshd             │
│                          │              │ WSL Ubuntu-24.04               │
│ 你的私钥 lab_ed25519      │              │   /opt/lab/bin/labd-client     │
│ （只在你自己的电脑上）     │              │   labd（队列/策略/审计）        │
└──────────────────────────┘              │   labd-exec-tcp → labrunner    │
                                          │        → Python / MATLAB       │
                                          └────────────────────────────────┘
```

四句话说明各自的分工：

1. **你的私钥永远不离开你的电脑**，MCP 配置里只写它的**路径**。
2. 你连的是 **2222 端口**（WSL），不是 22（Windows）。labd 跑在 WSL 里。
3. 作业最终在 **Windows 侧**由 `labrunner` 执行，所以作业里的路径要写 **Windows 路径**（`D:/...`）。
4. 你的 agent 不会直接拿到一台 shell，只能调用四个受控工具（下表）。

| 工具 | 作用 | 什么时候用 |
|---|---|---|
| `lab_workstation` | 队列 / 执行器 / GPU / 磁盘 | 每次提交前先看一眼 |
| `lab_plan` | 判断该本地跑还是远端跑 | 任务较重、拿不准时 |
| `lab_job` | 提交 / 查询 / 日志 / 取消 | 真正干活 |
| `lab_usage` | 用量与磁盘余量 | 偶尔看，`scan=true` 很慢 |

---

## 1. 前置条件（5 项，逐条打勾）

在 **PowerShell** 里依次执行，每条的期望输出都写在下面。

### 1.1 系统里有 ssh

```powershell
ssh -V
```

```
OpenSSH_for_Windows_9.5p2, LibreSSL 3.8.2
```

版本号不重要，**能打印出来就行**。没有的话：设置 → 系统 → 可选功能 → 添加 → "OpenSSH 客户端"。

### 1.2 有 Python 3.9+

```powershell
py -3 --version
```

```
Python 3.11.9
```

`py` 不是命令的话，先用 `python --version` 试试，并把后面配置里的 `py -3` 换成 `python` 的绝对路径。

### 1.3 能连到工作站

```powershell
Test-NetConnection 192.0.2.10 -Port 2222 -InformationLevel Quiet
```

```
True
```

`False` 或卡住：见 [§10 故障排查](#10-故障排查) 的 F1。

> **在校外或校园无线连不上时**：先拨 RVPN（aTrust），拿到 `210.32.x.x` 地址后重试。RVPN 的作用就是让你"看起来在校园网内"。

### 1.4 知道自己的 Linux 用户名

找管理员确认，形如 `<LAB_USER>`。**不是** Windows 账户名，也**不是** `a`。

### 1.5 拿 group 包 / 仓库，运行安装器

标准来源二选一：

- **仓库**：clone `zju-ssh-helper`（当前 private，未来 public），向管理员私下要
  `config.local.json`，放到仓库根 `group/`；
- **zip**：收管理员发的 `group-<ver>.zip`，解压后自带 `lab-mcp/` 与
  `group/config.local.json`。

安装（Windows）：

```powershell
cd lab-mcp
.\install.ps1 -User <你的Linux用户名>
```

macOS / Linux 用 `./install.sh --user <你的Linux用户名>`。

安装器会校验 `SHA256SUMS.txt`、把 `lab_mcp.py` 复制到
`%LOCALAPPDATA%\lab-mcp\lab_mcp.py`，并生成 `mcp-config.json`（连接参数来自
`group/config.local.json`，不用手抄）。

> 校验版本：`py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" --version` 应输出
> `{"name": "lab-mcp", "version": "0.2.0"}`。**低于 0.2.0 的版本可能仍带硬编码连接信息**，
> 必须换新版。不要从全员可写的共享目录直接运行。

---

## 2. 生成专用密钥（只做一次）

### 2.1 命令

```powershell
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
```

- 提示 `Enter passphrase` 时**直接回车**（空口令）。原因：MCP 以 `BatchMode=yes` 运行，不会弹口令框；设了口令反而连不上。
- 提示 `Overwrite (y/n)?` 说明这个路径已有密钥 —— **停下来**，先确认是不是你之前生成的，别随手覆盖。

成功后会得到两个文件：

```
C:\Users\<你>\.ssh\lab_ed25519        ← 私钥，永不外发
C:\Users\<你>\.ssh\lab_ed25519.pub    ← 公钥，交给管理员
```

### 2.2 三条红线

1. **私钥不进聊天、不进仓库、不进共享盘、不贴给 agent。**
2. 一台设备一把钥匙；换电脑就重新生成，旧的告诉管理员吊销。
3. 不要把 `.ssh` 整个目录打包发人。

---

## 3. 登记公钥（你交，管理员装）

### 3.1 打印指纹并抄下来

```powershell
ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"
```

```
256 SHA256:/KdKMPyAIUVOfz+ksN736wmWGql7rSC338StNmAPHFY <LAB_USER>@orangeofcarl0 (ED25519)
```

**把 `SHA256:` 后面那串记下来**，稍后要和管理员核对。

### 3.2 交给管理员

把 **`.pub` 文件**（只交这一个，不是私钥）发给管理员，并**换一个渠道**（当面、语音、群里 @）念出指纹的前 8 位。

```powershell
Get-Content "$env:USERPROFILE\.ssh\lab_ed25519.pub"
```

```
<SSH_PUBLIC_KEY> <LAB_USER>@orangeofcarl0
```

### 3.3 管理员那边做什么（供对照，你不用执行）

```bash
# 在 WSL（Ubuntu-24.04）里以 root 执行
PUB='ssh-ed25519 AAAA...你的公钥... 你的注释'
GRP=$(id -gn <你的用户名>)
install -d -m 700 -o <你的用户名> -g "$GRP" /home/<你的用户名>/.ssh
touch /home/<你的用户名>/.ssh/authorized_keys
grep -qxF "$PUB" /home/<你的用户名>/.ssh/authorized_keys || echo "$PUB" >> /home/<你的用户名>/.ssh/authorized_keys
chown -R <你的用户名>:"$GRP" /home/<你的用户名>/.ssh
chmod 700 /home/<你的用户名>/.ssh
chmod 600 /home/<你的用户名>/.ssh/authorized_keys
```

`authorized_keys` 的权限必须是 `600` 且属主是你 —— **组或其他用户可写时 sshd 会静默忽略整个文件**。

---

## 4. 预置 known_hosts（这一步最容易被跳过，也最容易卡死你）

### 4.1 为什么必须先做

`lab_mcp.py` 调用 ssh 时带 `BatchMode=yes`。首次连接时 ssh 想问你"是否信任这台主机"，但 BatchMode **禁止任何交互**，于是直接失败：

```
Host key verification failed.
```

而 MCP 只会把它包装成一句 `labd 调用失败（status）：...`，看起来像服务挂了。**实际原因只是 known_hosts 是空的。**

### 4.2 正确做法：先核对指纹，再写进去

```powershell
# 1) 取出工作站的主机公钥指纹
ssh-keyscan -p 2222 -t ed25519 192.0.2.10 2>$null | ssh-keygen -lf -
```

```
256 SHA256:<HOST_FINGERPRINT> [192.0.2.10]:2222 (ED25519)
```

**拿着这串指纹去问管理员**（或对照本组公告）确认真实值。**不要直接 trust on first use。**

### 4.3 指纹确认后，写入 known_hosts

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o StrictHostKeyChecking=accept-new `
    <你的用户名>@192.0.2.10 "echo OK"
```

`accept-new` 的意思是：**第一次**连接时自动接受并写入 known_hosts，之后如果指纹变了就拒绝连接。这样就补上了 MCP 缺的那一步。

---

## 5. 裸 SSH 验证（MCP 之前必须过）

### 5.1 认证能不能过

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <你的用户名>@192.0.2.10 "echo LAB_OK; id"
```

期望输出：

```
LAB_OK
uid=1002(<LAB_USER>) gid=1003(<LAB_USER>) groups=1003(<LAB_USER>),1002(labusers)
```

要点：

- `-o BatchMode=yes` 是**故意加的** —— MCP 就是这么连的，这里通不过，MCP 一定通不过。
- `-o IdentitiesOnly=yes` 也是故意加的 —— 强迫 ssh 只用这一把钥匙，避免 ssh-agent 里别的 key 干扰。
- 看到 `Permission denied (publickey)` → 公钥还没装上，回 §3。
- 看到 `Host key verification failed` → §4 没做。

### 5.2 labd 能不能调

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <你的用户名>@192.0.2.10 "/opt/lab/bin/labd-client --call hello '{}'"
```

期望输出：

```json
{
  "ok": true,
  "uid": 1002,
  "user": {
    "uid": 1002,
    "name": "<LAB_USER>",
    "role": "user",
    "weight": 1.0,
    "quota_soft_gb": 50.0,
    "quota_hard_gb": 100.0,
    "created": "2026-11-14T12:00:18+00:00"
  },
  "server": "labd",
  "version": "0.1.0",
  "capabilities": ["jobs", "events", "usage", "executor"]
}
```

**这两步不过，不要往下配 MCP** —— 先解决网络和认证，否则你会在客户端里看到一堆看不懂的报错。

---

## 6. 配置客户端

### 6.1 Codex 桌面版（图形界面）

打开 Codex → 按 `Ctrl+,` 打开设置 → 左侧「集成」→ **插件**。

![MCP 服务器列表](images/onboarding/01-codex-mcp-list.jpg)

在「服务器」分组里应该能看到 `lab`，开关是**打开**的。点它右侧的「设置」：

![lab 服务器配置](images/onboarding/02-codex-lab-config.jpg)

照着填。**注意所有路径用正斜杠 `/`**，反斜杠写在 TOML/JSON 里需要转义，是新手最常见的坑。

| 字段 | 值 |
|---|---|
| 启动命令 | `py`（不在 PATH 里就填 Python 绝对路径，例如 `C:/Users/你/AppData/Local/Programs/Python/Python311/python.exe`） |
| 参数 | `-3` 和 `<lab_mcp.py 的绝对路径>`（两行，顺序不能反） |
| 环境变量 `LAB_HOST` | `192.0.2.10` |
| 环境变量 `LAB_PORT` | `2222` |
| 环境变量 `LAB_USER` | 你的 Linux 用户名 |
| 环境变量 `LAB_KEY` | `C:/Users/<你>/.ssh/lab_ed25519` ← **是路径，不是私钥内容** |
| 环境变量 `LAB_REMOTE_CLIENT` | `/opt/lab/bin/labd-client` |
| 工作目录 | `lab_mcp.py` 所在的目录 |

保存后**新建一个对话**（旧对话不会重新加载工具）。

> 如果 Codex 日志里出现 `timed out awaiting tools/list after 30s`，先确认 `lab_mcp.py` 是 0.2.0 或更新。

### 6.2 ZCode

编辑 `C:\Users\<你>\.zcode\cli\config.json`，**合并**进已有的 `mcp.servers`（不要整个文件覆盖）：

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

JSON 里反斜杠要写两个（`\\`）。改完重启客户端。

### 6.3 Claude Code

项目根目录下的 `.mcp.json`，结构同上，顶层键名是 `mcpServers`：

```json
{ "mcpServers": { "lab": { "command": "py", "args": ["-3", "..."], "env": { "...": "..." } } } }
```

---

## 7. 本地自测（不依赖任何客户端）

这一步能区分"是 MCP 的问题"还是"客户端配置的问题"。在 PowerShell 里：

```powershell
# 设好环境变量（当前窗口有效）
$env:LAB_HOST='192.0.2.10'
$env:LAB_PORT='2222'
$env:LAB_USER='<你的Linux用户名>'
$env:LAB_KEY="$env:USERPROFILE\.ssh\lab_ed25519"
$env:LAB_REMOTE_CLIENT='/opt/lab/bin/labd-client'

# 问它有哪些工具
'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' |
  py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" |
  ConvertFrom-Json | ForEach-Object { $_.result.tools.name }
```

期望输出四行：

```
lab_workstation
lab_plan
lab_job
lab_usage
```

再验证一次真实调用：

```powershell
'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"lab_workstation","arguments":{}}}' |
  py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" |
  ConvertFrom-Json | ForEach-Object { ($_.result.content[0].text | ConvertFrom-Json).workers[0].id }
```

期望输出：

```
<WORKSTATION>-labrunner
```

看到这个，说明 MCP → SSH → labd 整条链路都是通的，剩下的只是客户端配置。

> **注意**：如果你从 **Git Bash** 而不是 PowerShell 跑这些命令，MSYS 会把环境变量
> `LAB_REMOTE_CLIENT=/opt/lab/bin/labd-client` 改写成 `C:/Program Files/Git/opt/...`，
> 于是报 `No such file or directory` —— 这不是代码 bug。加 `MSYS2_ENV_CONV_EXCL='*'`，
> 或干脆用 PowerShell。

---

## 8. 第一次对话（在 agent 里）

新建对话，输入：

> 调用 `lab_workstation`，告诉我队列、执行器、GPU 和磁盘余量。

期望它返回一张表，类似：

| 项目 | 状态 |
|---|---|
| 队列 | 等待 0 个，运行 0 个，已完成 1 个 |
| 执行器 | `<WORKSTATION>-labrunner`，当前无任务，CPU 槽位 0/28 |
| GPU | 槽位 0/1，当前可用 |
| 磁盘 | 总计 1511.2 GB，已用 1409.3 GB（93.3%），剩余 101.9 GB |

对话右侧的「来源」里会出现 `lab` —— 说明工具确实挂进了这次会话。

> 磁盘长期在 93% 左右，**不要往 `D:` 写大型中间文件**；临时文件写到自己的 `cwd` 并记得清理。

---

## 9. 第一个作业

直接对 agent 说：

> 用 `lab_job` 提交一个 python 作业：`kind=python`，
> `argv=["D:/ProgramData/anaconda3/python.exe","-c","print(12345)"]`，
> `cwd="D:/lab-data/<你的用户名>"`，`class=cpu`，`timeout_sec=60`，
> `resources={cpu_slots:1, mem_mb:512, gpu:0}`。
> 拿到 job_id 后用 get 和 logs 跟到结束，把退出码和日志原文报给我。

期望回答形如：

> 作业 `20261129-183343-d8583e3a` 已完成（done），退出码为 0。
> 日志原文（未截断）：`12345`

`job_id` 的格式是 `<日期>-<时分秒>-<8位哈希>`，例如 `20261129-183343-d8583e3a`。

**作业字段速查：**

| 字段 | 说明 | 注意 |
|---|---|---|
| `kind` | `python` / `matlab` / `container` / `shell` | 普通用户不能用 `shell` 跑任意命令 |
| `argv` | 命令 + 参数数组 | **Windows 路径**，正斜杠 |
| `cwd` | 工作目录 | 用 `D:\lab-data\<你的用户名>\...`；`/mnt/d/...` 是 WSL 路径，Windows 执行器打不开。别人的目录会**告警但放行**（不是拒绝） |
| `class` | `cpu` / `gpu` / `batch` / `io` / `interactive` | 影响排队顺序 |
| `timeout_sec` | 超时秒数 | 一定要设，超时会被 Job Object 整棵杀树 |
| `resources` | `cpu_slots` / `mem_mb` / `gpu` | 写大队列会等到你，占不满也不会替你放大 |

MATLAB 是例外：许可证绑在交互账户 `a` 上，`kind=matlab` 会被拒绝。请用

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <你>@192.0.2.10 "~/bin/labctl run matlab -- <你的 .m 文件>"
```

---

## 10. 故障排查

### F1 连不上 2222

按顺序排查，**每一步的结论都能排除掉一层**：

```powershell
# 1) 端口通不通
Test-NetConnection 192.0.2.10 -Port 2222 -InformationLevel Quiet
# 2) 路径到不到
tracert -d -h 10 192.0.2.10
# 3) 22 通不通（用来区分"整个主机不可达"还是"只有 WSL 转发挂了"）
Test-NetConnection 192.0.2.10 -Port 22 -InformationLevel Quiet
```

| 结果 | 含义 | 处理 |
|---|---|---|
| 22 通、2222 不通 | WSL sshd 或 portproxy 挂了 | 找管理员；临时用 22 应急 |
| 两个都不通、tracert 最后几跳全黑 | 主机不可达（网线/WSL 没起） | 找管理员或去机房看 |
| 两个都不通、但能 ping 通网关 | 大概率主机侧防火墙 | 见 F2 |

### F2 明明规则放行了，还是 timeout

**Windows 防火墙里 Block 优先于 Allow。** 如果工作站上开了 Clash Verge 的 TUN 模式，它会建一条名为 `verge-mihomo` 的「禁止一切入站」规则，把所有 Allow 规则压掉，表现就是"回环自测正常、外部一律超时"。

工作站上已经装了守护任务 `LAB-ClashSSHGuard` 自动处理（每分钟检查一次），所以正常情况下你不用管。如果症状复发，让管理员执行：

```powershell
Get-ScheduledTask -TaskName LAB-ClashSSHGuard | Select-Object TaskName, State
Get-Content C:\ProgramData\lab\logs\clash-ssh-guard.log -Tail 5
```

### F3 `Permission denied (publickey)`

| 可能 | 检查 |
|---|---|
| 公钥没装上 | 让管理员看 `authorized_keys` 里有没有你那一行 |
| 用错了 key | 命令里有没有 `-i` 指向 `lab_ed25519` |
| 用户名错了 | `LAB_USER` 是不是你的 Linux 用户名 |
| 私钥权限不对 | Windows 上一般没问题；Linux/macOS 上必须 `chmod 600` |

### F4 `Host key verification failed`

§4 没做。回去做。

### F5 agent 里看不到 `lab` 工具

1. 先跑 §7 的本地自测 —— 自测过不了，客户端怎么配都没用。
2. 自测过了但 agent 里没有：配置语法/路径写错，或**没重启客户端**。
3. Codex 看日志有没有 `timed out awaiting tools/list` → 版本低于 0.2.0。

### F6 作业立刻 failed

```powershell
# 外层单引号传 JSON：PowerShell 里 \" 不是转义，\" 会把参数拆坏（F6 曾因此不可用）
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <你>@192.0.2.10 `
    '/opt/lab/bin/labd-client --call job.logs ''{"job_id":"<你的job_id>","tail":200}'''
```

常见原因：`argv[0]` 路径不存在、`cwd` 不存在、`cwd` 不在允许范围、超时太短。

### F7 策略拒绝 `cwd`

`cwd` 必须是 Windows 能打开的路径（`D:\lab-data\<你的用户名>\...`）。`/mnt/d/...` 是 WSL 视角的路径，
Windows 执行器会报 "directory name is invalid"；别人的目录只会在结果里带一条告警，不会被拒绝。

---

## 11. 安全红线（四条）

1. **私钥不进 MCP 配置、聊天、仓库、共享盘。**
2. **不共用 key**，一台设备一把；丢了立刻告诉管理员吊销。
3. **不把密码/token/敏感数据写进 `argv` / `env` / `cwd`** —— 这些都会被记进审计库。
4. **不试图绕过策略**（改 `cwd`、伪造 `kind`、直接连执行器）。违规会被记进审计，不是"技术问题"。

另外三条能力边界，避免误期待：

- MCP **不能 sudo**、**不能恢复误删**、**不能上传本地文件**；
- 作业跑在 Windows 的 `labrunner` 下，不是你的 WSL 用户；
- MATLAB 走的是另一条老通道（`labctl run matlab`）。

---

## 12. 管理员侧清单（发给管理员对照）

开户与发放：

1. 建 WSL 账户并把**主组设为 `labusers`**（这个组不存在时先 `sudo groupadd labusers`，或重跑 `install-wsl.sh --ensure-group`）：
   ```bash
   sudo useradd -m -s /bin/bash -g labusers <用户名>
   sudo install -d -m 0700 -o <用户名> -g <用户名> /home/<用户名>/.ssh
   ```
2. 装公钥：见 §3.3，核对指纹后再写（写入 `/home/<用户名>/.ssh/authorized_keys`，`chown <用户名>:` + `chmod 600`）
3. 告知四件事：**用户名**、**主机 `192.0.2.10:2222`**、**主机指纹前 8 位**、
   **私下发的 `config.local.json`**（让组员放进仓库根 `group/`，或用 group zip）
4. 让对方先跑 §5 两步，通过了再发 MCP 配置模板

回收：

1. 从 `authorized_keys` 删掉对应行（编辑前先备份）
2. `sudo usermod -L <用户名>` 锁定账户
3. 如果对方有在跑的作业：`/opt/lab/bin/labd-client --call job.cancel '{"job_id":"..."}'`
4. 记录到审计日志（谁、何时、为什么）

---

## 13. 一页速查

```powershell
# 1 生成密钥
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"

# 2 指纹
ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"

# 3 预置 known_hosts（先核对指纹！）
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o StrictHostKeyChecking=accept-new <你>@192.0.2.10 "echo OK"

# 4 验证
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes <你>@192.0.2.10 "echo LAB_OK; id"

# 5 验证 labd
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes <你>@192.0.2.10 "/opt/lab/bin/labd-client --call hello '{}'"
```

配好之后，日常只需要对 agent 说一句：

> 看看工作站现在忙不忙。

---

*最后更新：2026-11-30。文中所有命令和输出都来自实机验证（<WORKSTATION>，`192.0.2.10:2222`，用户 `<LAB_USER>`，`lab-mcp 0.2.0`）。*

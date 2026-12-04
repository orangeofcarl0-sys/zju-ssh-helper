# 接入 Prompt：交给组员的 agent 执行

> **用法**：管理员把 §1 主 Prompt 里的 `<占位符>` 换成实际值，整段复制给组员的 agent
> （Codex / ZCode / Claude Code 都行）。组员不需要看懂每一行——agent 会按阶段执行、
> 每步贴真实输出、失败就停。
>
> **配套**：逐步手册 [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md)；
> 字段/排错 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)。
>
> **最后核对**：2026-12-02（`lab-mcp 0.6.0`）。

---

## 0. 为什么用 prompt 而不是截图

| | 截图 | 这份 prompt |
|---|---|---|
| 组员要做什么 | 照着图一步步点、敲 | 粘一次，agent 自己跑 |
| 版本变了 | 图就过时了 | 输出不对会立刻暴露 |
| 卡住时 | 回头看哪步点错了 | agent 会指出失败的那一步和原因 |
| 管理员成本 | 每人都要讲一遍 | 改几个占位符发出去 |

GUI 部分以文字步骤为准；如需补截图，先脱敏账号/地址/路径，再放进
`docs/images/onboarding/`。「敲命令」的部分以 prompt 为准。

---

## 1. 主 Prompt（复制这一整段）

```text
你是本机（Windows 11）的接入助手。任务：把课题组工作站 labd 的 MCP 接好，并给出验收报告。

════ 硬性约束（违反即停止）════
1. 永远不要打印、复制、上传 lab_ed25519 私钥的内容。只允许引用它的路径。
2. 不要覆盖已存在的 %USERPROFILE%\.ssh\lab_ed25519 或 .pub。若已存在，跳到阶段 3
   并说明“复用现有密钥”。
3. 写任何配置文件（config.toml / config.json / .mcp.json）之前，先备份为
   <原名>.bak-<时间戳>，并在回答里说明改了什么。
4. 不要提权、不要 sudo、不要改防火墙、不要动系统代理。本任务不需要。
5. 每一步：先给命令，再执行，再贴真实输出。失败就停下来解释原因，不要猜测性重试。
6. 不要把我没给你的路径、用户名、密钥“猜”出来。缺信息就问我。

════ 环境常量（由管理员填写）════
工作站地址       : <LAB_HOST>
SSH 端口         : 2222          （WSL sshd，不是 22）
远端 labd 客户端  : /opt/lab/bin/labd-client
主机 ed25519 指纹 : <HOST_FINGERPRINT>   （管理员从私有记录里填）
我的 Linux 用户名 : <LAB_USER>
个人工作区        : <DATA_ROOT_WIN>\<LAB_USER>（安装器会派生/确认）
解压目录          : <解压后的根目录，例如 C:/Users/<我>/lab/zju-ssh-helper-v2026.12.01>
lab_mcp.py 路径   : <安装后的绝对路径，例如 C:/Users/<我>/AppData/Local/lab-mcp/lab_mcp.py>
私有连接配置      : <解压目录>/group/config.local.json（group zip 已内置；公开包需另放）
我用的客户端      : <Codex / ZCode / Claude Code 三选一>

════ 阶段 1：体检（只读，不通过就停）════
依次执行并列表汇报：
  py -3 --version
  ssh -V
  Test-NetConnection <LAB_HOST> -Port 2222 -InformationLevel Quiet
判定：
  - Python < 3.9   → 停，说明需要装 Python
  - ssh 不存在      → 停，说明需要在“可选功能”里装 OpenSSH 客户端
  - 端口测试 False  → 停，告诉我先连校园网或拨 RVPN 再重试
三项都过 → 进入阶段 2。

════ 阶段 2：密钥 ════
先检查 %USERPROFILE%\.ssh\lab_ed25519 是否存在。
  - 存在 → 跳到阶段 3（复用），并告诉我这把钥匙的指纹。
  - 不存在 → 执行：
      ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
    口令必须留空（直接回车两次）。原因：MCP 以 BatchMode 运行，无法响应口令提示。
    然后执行 ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"，把指纹原样贴给我，
    并提醒我：“把这个指纹通过另一个渠道（当面/语音）发给管理员核对。”

════ 阶段 3：主机指纹核对（防中间人）════
执行：
  ssh-keyscan -p 2222 -t ed25519 <LAB_HOST> 2>$null | ssh-keygen -lf -
把得到的指纹与“环境常量”里的比对：
  - 不一致 → 立即停止。明确告诉我：“主机指纹不符，可能是中间人，或工作站重装过。”
             不要继续，不要 accept-new。
  - 一致  → 执行下面这条，把主机公钥写进 known_hosts（必须做，否则 MCP 会因
             BatchMode 无法回答 host key 提问而失败）：
      ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o StrictHostKeyChecking=accept-new `
          <LAB_USER>@<LAB_HOST> "echo HOSTKEY_OK"

════ 阶段 4：认证验证（两次，都必须带 BatchMode）════
第一次（认证）：
  ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
      <LAB_USER>@<LAB_HOST> "echo LAB_OK; id"
  期望：LAB_OK，以及 uid/gid/组信息。
第二次（labd）：
  ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
      <LAB_USER>@<LAB_HOST> "/opt/lab/bin/labd-client --call hello '{}'"
  期望：JSON 里 "ok": true 和我的 uid。
失败对照：
  Permission denied (publickey) → 公钥没装上，回到“交给管理员登记”，不要自己乱试。
  Host key verification failed  → 阶段 3 没做完。
  Connection timed out          → 网络问题，回阶段 1。

════ 阶段 5：安装并确认 lab_mcp.py 版本 ════
先检查解压目录布局（group/ 必须与 lab-mcp/ 平级）：
  <解压目录>\lab-mcp\
  <解压目录>\group\config.local.json
如果 config 不在这个位置，停下来问我路径，不要猜。布局正确时运行：
  cd <解压目录>\lab-mcp
  .\install.ps1 -User <LAB_USER>
  # 如果配置里没有 workspace_root，或要我指定工作区：
  # .\install.ps1 -User <LAB_USER> -Workspace "<个人工作区>"
（只有布局不同才追加 -Config "<私有连接配置>"）
安装器会校验配置与 SHA256、复制到 %LOCALAPPDATA%\lab-mcp\lab_mcp.py，
生成 mcp-config.json；配置里有 workspace_root 时会派生 LAB_WORKSPACE；
并在 ~/.ssh/config 写一个 Host lab 块（已有同名 Host 会中止；可用 -NoSshConfig 跳过）。
然后运行：
  py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" --version
  - 必须输出 0.6.0 或更新。低于 0.6.0 没有 lab_shell/直连默认，停下来告诉我换新版。
  - 同时确认文件能被 py -3 执行：把阶段 6 的 tools/list 请求粘进 stdin，
    能返回 JSON 即算通过（lab_mcp.py 没有 --help，直接运行会等 stdin）。

════ 阶段 6：本地 stdio 自测（不依赖任何客户端）════
在 PowerShell 里设置当前会话的环境变量：
  $env:LAB_HOST='<LAB_HOST>'; $env:LAB_PORT='2222'; $env:LAB_USER='<LAB_USER>'
  $env:LAB_KEY="$env:USERPROFILE\.ssh\lab_ed25519"; $env:LAB_REMOTE_CLIENT='/opt/lab/bin/labd-client'
  $env:LAB_WORKSPACE='<DATA_ROOT_WIN>\<LAB_USER>'
然后：
  '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' |
    py -3 "<lab_mcp.py 路径>" | ConvertFrom-Json | ForEach-Object { $_.result.tools.name }
  期望九行：lab_workstation / lab_plan / lab_job / lab_usage / lab_exec /
  lab_put / lab_get / lab_ssh / lab_shell（设了 LAB_DISABLE_SSH=1 时只有前七个）
再发一次 initialize，确认 instructions 里出现 <LAB_WORKSPACE>：
  '{"jsonrpc":"2.0","id":3,"method":"initialize","params":{}}' |
    py -3 "<lab_mcp.py 路径>" | ConvertFrom-Json | ForEach-Object { $_.result.instructions }
再：
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"lab_workstation","arguments":{}}}' |
    py -3 "<lab_mcp.py 路径>" |
    ConvertFrom-Json | ForEach-Object { ($_.result.content[0].text | ConvertFrom-Json).workers[0].id }
  期望：<WORKSTATION>-labrunner
再同步跑一条 lab_exec（约 2–5 秒）：
  '{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"lab_exec","arguments":{"code":"print(12345)","timeout_sec":60}}}' |
    py -3 "<lab_mcp.py 路径>" | ConvertFrom-Json | ForEach-Object { $_.result.content[0].text }
  期望 JSON 里 state=done、exit_code=0、output 含 12345。
注意：如果你（agent）是在 Git Bash 里跑这两条，MSYS 会篡改 LAB_REMOTE_CLIENT 的值，
必须改用 PowerShell，或加 MSYS2_ENV_CONV_EXCL='*'。这条命令请在 PowerShell 里执行。

════ 阶段 7：写客户端配置（按我的客户端选一个）════
通用环境变量（通常是这六个；没有 LAB_WORKSPACE 时是五个）：
可选：LAB_DISABLE_SSH=1 关闭 lab_ssh/lab_shell；LAB_PYTHON 覆盖 lab_exec 解释器；
LAB_XFER_MB 调整 lab_put/lab_get 上限（默认 8）。
  LAB_HOST=<LAB_HOST>
  LAB_PORT=2222
  LAB_USER=<LAB_USER>
  LAB_KEY=C:/Users/<本机用户名>/.ssh/lab_ed25519     ← 是路径，不是私钥内容
  LAB_REMOTE_CLIENT=/opt/lab/bin/labd-client
  LAB_WORKSPACE=<DATA_ROOT_WIN>\<LAB_USER>         ← 工作站上的 Windows 路径

A) Codex：配置文件 %USERPROFILE%\.codex\config.toml，追加
   [mcp_servers.lab]
   enabled = true
   command = "py"
   args = ["-3", "<lab_mcp.py 路径，正斜杠>"]
   cwd = "<lab_mcp.py 所在目录>"        ← 这是 MCP 进程的本地 cwd，不是作业 cwd
   [mcp_servers.lab.env]
   ...六个变量...
   写完后告诉我：还要在图形界面“设置 → 插件 → MCP 服务器”里能看到 lab，
   或者新建对话让客户端重新加载。

B) ZCode：%USERPROFILE%\.zcode\cli\config.json，合并进已有的 mcp.servers.lab
   （不要整文件覆盖）。
C) Claude Code：项目根目录 .mcp.json，顶层键 mcpServers.lab。

JSON 里反斜杠要写成 \\，TOML 里用正斜杠 / 或单引号字面量。写完打印改动摘要，
不要打印整个文件。

════ 阶段 8：验收报告（按这个格式给我）════
| 检查项 | 结果 | 证据 |
|---|---|---|
| Python / ssh / 端口 | 通过/失败 | 版本号、True/False |
| 密钥指纹 | SHA256:... | 你实际跑出来的 |
| 主机指纹比对 | 一致/不一致 | 两边指纹 |
| 裸 SSH | LAB_OK | uid=... |
| labd hello | ok:true | uid=... |
| 工作区 | LAB_WORKSPACE=<路径> | mcp-config.json + initialize.instructions |
| MCP tools/list | 9 个工具 | 工具名 |
| lab_workstation | <WORKSTATION>-labrunner | 实际返回 |
| lab_exec | state=done / exit_code=0 | 实际输出 |
| lab_shell | shell-ok | read 输出 |
| ssh lab | 能执行 hostname | `ssh lab "hostname"` |
| 客户端配置 | 已写入/待手动 | 文件路径 |

最后给出：
1. 我下一步该做什么（例如“重启客户端后新建对话，说：调用 lab_workstation”）。
2. 任何你跳过或不确定的步骤（不要假装通过）。
3. 如果全部通过，给一条提交冒烟作业的指令让我复制。
```

---

## 2. 管理员发放时的替换

| 占位符 | 换成 | 备注 |
|---|---|---|
| `<LAB_HOST>` | 工作站地址 | 私有值，不要写进公开文档 |
| `<HOST_FINGERPRINT>` | 主机 ed25519 指纹 | 从私有记录取；另发前 8 位让组员独立核对 |
| `<LAB_USER>` | 该组员的 Linux 用户名 | 不是 Windows 账户名 |
| `<lab_mcp.py 路径>` | 安装后的绝对路径 | 统一用 `C:/Users/<他>/AppData/Local/lab-mcp/lab_mcp.py` |
| `<私有连接配置>` | `group/config.local.json` 路径 | 公开包放在 `<解压目录>/group/`；group zip 已内置 |
| `<客户端>` | 他实际用的客户端 | 决定阶段 7 走哪个分支 |

> **不要**只依赖 prompt 里的指纹常量。另发一条消息/口头告诉他前 8 位，
> 让他能独立核对——否则等于没核对。

---

## 3. 最短版（懒人用）

```text
帮我接上课题组工作站的 MCP。工作站 <LAB_HOST>:2222，远端客户端
/opt/lab/bin/labd-client，主机指纹应为 <HOST_FINGERPRINT>。
我的 Linux 用户名是 <LAB_USER>，个人工作区是 <DATA_ROOT_WIN>\<LAB_USER>。
我拿到的是 <group zip / 公开 Release 包>，解压在 <解压目录>；
group/config.local.json <已内置 / 由管理员单独发到该目录>。我用 <客户端>。

要求：
1. 先体检：py -3 --version、ssh -V、Test-NetConnection <LAB_HOST> -Port 2222 -InformationLevel Quiet
2. 没有 ~/.ssh/lab_ed25519 就生成（空口令），有就复用；把指纹给我
3. ssh-keyscan 核对主机指纹，不一致立即停止；一致再用 accept-new 写 known_hosts
4. 两次验证：echo LAB_OK; id  和  labd-client --call hello '{}'，都要带 -o BatchMode=yes
5. 先跑 lab-mcp/install.ps1（读 config.local.json），确认 LAB_WORKSPACE 已生成，
   再确认 lab_mcp.py 版本 >= 0.6.0
6. 本地自测 tools/list 出九个工具、lab_workstation 出 <WORKSTATION>-labrunner，
   再跑一次 lab_exec 的 print(12345) 和 lab_shell 的 echo shell-ok
7. 最后写客户端配置，并给我一张验收表：哪步通过、证据是什么、哪步没做

红线：不许打印私钥内容；不许覆盖已有密钥；不许 sudo；失败就停，不要猜。
```

---

## 4. 给 agent 的验收话术（第一次对话）

配置完成后，让组员对客户端说：

> 调用 `lab_workstation`，告诉我队列、执行器、GPU 和磁盘余量。

成功标志：返回一张表，且右侧「来源」出现 `lab`。

再跑冒烟作业：

> 用 `lab_job` 提交一个 python 作业：`kind=python`，
> `argv=["<PYTHON_BASE>","-c","print(12345)"]`，
> `cwd="<LAB_WORKSPACE>"`（可省略，默认就是个人工作区），`class=cpu`，`timeout_sec=60`，
> `resources={cpu_slots:1, mem_mb:512, gpu:0}`。
> 拿到 job_id 后用 get 和 logs 跟到结束，报退出码和日志原文。

成功标志：`done`、退出码 0、日志 `12345`。

---

## 5. 如果 agent 卡住了

把它的输出原样发给管理员，并附上这三条：

```powershell
Test-NetConnection <LAB_HOST> -Port 2222 -InformationLevel Quiet
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "echo LAB_OK"
ssh-keyscan -p 2222 -t ed25519 <LAB_HOST> 2>$null | ssh-keygen -lf -
```

对应关系见 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §6 的 F1–F12。

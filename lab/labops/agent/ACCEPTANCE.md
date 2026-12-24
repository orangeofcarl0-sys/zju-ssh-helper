# labops 站侧验收 runbook（Stage D 已通过）

> 受众：工作站管理员。所有命令都在**站机**或管理员自己的机器上执行；文档里
> `<LAB_HOST>`、`<STATION_REPO>`、`<PEER>` 是占位符，不要写真实值。
>
> 状态：A–D 与 F–H 均已完成并留档；本文保留命令与记录模板，供复验/迁移使用。
> 当前项目语义与边界见 [`README.md`](README.md) §0 与
> [`TAKEOVER-PLAN.md`](TAKEOVER-PLAN.md)。
>
> 初次上线顺序：**B（真实 provider 端到端）可以先做**，只需要 loopback；A（mirrored）
> 需要维护窗口；C（安装器）在 B 通过后做；D（resume 演练）在 C 之后做。
> A 与 B/C/D 互不阻塞。

## 0. 记录表

每次执行留一行，写进私有运维记录（不要提交公开仓库）：

| 项 | 日期 | 执行人 | 结果 | 证据路径 |
|---|---|---|---|---|
| A mirrored | | | pass / rollback | `ipconfig`、`tailscale status`、`wslinfo` 输出 |
| B E2E | | | pass / fail | `audit/decisions.jsonl`、面板截图 |
| C install | | | pass / fail | `Get-ScheduledTaskInfo`、`host.log` |
| D resume | | | pass / fail | 审计行数、archive 文件数、`--verify-audit` |

---

## A. mirrored 网络切换（已执行，2026-12-11）

### A.1 目的与影响

目标：让 WSL 的 `127.0.0.1` 与 Windows loopback 双向互通，使
`ssh -L 8765:127.0.0.1:8765 lab`（落到 WSL sshd）能访问 Windows 上的面板。

影响：`wsl --shutdown` 会停掉 WSL 里的 `labd`、`labd-exec-tcp` 和所有正在跑的
作业；Windows 执行器的 SSH 隧道会断。必须排维护窗口。

**2026-12-11 实测结果：已切到 `mirrored` 并通过回归。** 站机 `.wslconfig`
保留原 `memory/processors/swap` 配置，新增 `networkingMode=mirrored`；
`ZJU-WSL-PortProxy` 任务保持 **Disabled**，2222 由 WSL sshd 直接绑定；
外部 `ssh lab`、labd、执行器、GPU、DNS、Tailscale 均正常。

### A.2 推荐方式：脚本

仓库内脚本：[`apply-wsl-mirrored.ps1`](../../windows/apply-wsl-mirrored.ps1)。

```powershell
# 只读检查（模式、.wslconfig、portproxy、任务、Tailscale、labd 空闲）
.\lab\windows\apply-wsl-mirrored.ps1 -Action Check

# 维护窗口内切换；失败自动回滚
.\lab\windows\apply-wsl-mirrored.ps1 -Action Apply

# 手动回滚（恢复 .wslconfig、重建 2222 代理、启用 portproxy 任务）
.\lab\windows\apply-wsl-mirrored.ps1 -Action Rollback
```

脚本行为：

- 切换前要求 `labd queue=0 running=0`（`-Force` 可跳过，不建议）；
- 备份 `.wslconfig` 到 `%ProgramData%\lab\backup\`，状态写入
  `%ProgramData%\lab\wsl-mirrored.state.json`；
- 停 `LAB-Executor`、停用 `ZJU-WSL-PortProxy`、删除 2222 portproxy；
- 写 `networkingMode=mirrored`，`wsl --shutdown`，只等待**默认发行版**停止
  （不因 docker-desktop 残留而误判超时）；
- 验证 mode/labd/labd-exec-tcp/loopback/Tailscale/labd 状态，注册
  `LABOPS-WSL-Boot`（用户 `a`，AtLogOn + 每 5 分钟 `wsl -e true`），启动执行器；
- 失败自动回滚并重建 2222 代理；日志在
  `%ProgramData%\lab\logs\wsl-mirrored-<ts>.log`。

**注意（实测）：**

- 脚本里“Windows 访问自己 LAN IP:2222”的自测可能因 hairpin 失败，只记 WARN、
  不触发回滚；成员路径必须从**另一台机器**验证 `ssh -p 2222`。
- `ZJU-WSL-PortProxy` 任务以 SYSTEM 运行，日志一直报
  `WSL_E_LOCAL_SYSTEM_NOT_SUPPORTED`，从未真正建过代理；它在 mirrored 下
  保持 **Disabled**。NAT 回滚时脚本会以 `a` 直接重建代理，不依赖该任务。
- `LABOPS-WSL-Boot` 负责任务计划层面的 WSL 启动/保活（AtLogOn + 5 分钟），
  避免重启后 2222 无人监听；用 `-Action BootTask` 可幂等重建。

### A.3 手工步骤（脚本不可用时）

```powershell
# 1) 停执行器与 portproxy 任务，删除 2222 代理
Stop-ScheduledTask -TaskName LAB-Executor
Stop-ScheduledTask -TaskName ZJU-WSL-PortProxy
Disable-ScheduledTask -TaskName ZJU-WSL-PortProxy
netsh interface portproxy delete v4tov4 listenport=2222 listenaddress=0.0.0.0

# 2) 在“运行 WSL 的管理员账户”的 %UserProfile% 下编辑 .wslconfig，
#    在 [wsl2] 段加 networkingMode=mirrored（保留 memory/processors/swap）
notepad $env:USERPROFILE\.wslconfig

# 3) 重启 WSL
wsl.exe --shutdown
wsl.exe -e bash -lc 'wslinfo --networking-mode'   # 期望 mirrored
wsl.exe -e bash -lc 'systemctl is-active labd'

# 4) 启动执行器
Start-ScheduledTask -TaskName LAB-Executor
```

### A.4 回归矩阵（2026-12-11 全绿）

| 项 | 命令 | 结果 |
|---|---|---|
| 模式 | `wslinfo --networking-mode` | mirrored |
| labd | `systemctl is-active labd labd-exec-tcp` | active / active |
| 执行器 | `labd-client --call status '{}'` | worker 在线，queue/running 0 |
| 成员 SSH | 另一台机器 `ssh -p 2222 <LAB_HOST>` | 通（外部 LAN，非 hairpin） |
| 真实作业 | `labctl run py` 小脚本 | 输出 42 |
| GPU | `labctl gpu` | RTX 5070 Ti |
| DNS | `getent hosts github.com` | 解析成功 |
| portproxy | `netsh interface portproxy show all` | 空 |
| portproxy 任务 | `Get-ScheduledTask ZJU-WSL-PortProxy` | Disabled |
| Tailscale | `tailscale status` / BackendState | Running |
| 面板 loopback | `verify-wsl-loopback.ps1 -Port 8765` | LOOPBACK_OK |
| WSL 保活任务 | `Get-ScheduledTask LABOPS-WSL-Boot` | Ready（AtLogOn + 5min） |

### A.5 停止条件与回滚

出现任一情况：**先回滚，再排查**。

- loopback 探测失败（检查 `firewall`/Hyper-V 防火墙）；
- 外部成员 SSH 2222 断；
- Tailscale 掉线；
- labd 或 lab-exec 隧道起不来；
- DNS 解析失败。

回滚：`apply-wsl-mirrored.ps1 -Action Rollback`，或手工恢复 `.wslconfig`、
`wsl --shutdown`、重新启用/启动 `ZJU-WSL-PortProxy` 任务、启动执行器，并复测
A.4。回滚后若仍要可视化，走备用方案：宿主放 WSL（见
[`UI-RESEARCH.md`](UI-RESEARCH.md) §9.1 方案 A）。

---

## B. 真实 provider 端到端

### B.1 前置

- 站侧有 OpenAI-compatible 端点（Ollama/vLLM/LM Studio），模型**支持 tool
  calling**；上下文建议 ≥32k（instructions 由 SYSTEM + AGENTS + skill + tiers
  拼成）。
- reviewer 已配置（与 operator 同模型也可以，按站侧要求配置）；未配置时 T2/T4 会
  deny（T0/T1 自动放行）。
- 先不要装计划任务，用临时 state 目录手动跑，避免污染正式审计。

### B.2 配置

临时目录示例（管理员 PowerShell）：

```powershell
$state = "D:\lab-data\labops-accept"
New-Item -ItemType Directory -Force $state | Out-Null
@'
{
  "repo": "<STATION_REPO>",
  "model": "labops-local/<MODEL_ID>",
  "provider_base_url": "http://127.0.0.1:11434/v1",
  "provider_api_key": "",
  "reviewer_url": "http://127.0.0.1:11434/v1",
  "reviewer_model": "<REVIEWER_MODEL_ID>",
  "gate_python": "<PYTHON_EXE>",
  "ui_bind": "127.0.0.1",
  "ui_port": 8765
}
'@ | Set-Content "$state\config.json" -Encoding UTF8

# config.json 在 state 目录；env 优先
$env:LABOPS_STATE_DIR = $state
$env:LABOPS_AGENT_MODEL = "labops-local/<MODEL_ID>"
$env:LABOPS_PROVIDER_BASE_URL = "http://127.0.0.1:11434/v1"
$env:LABOPS_REVIEWER_URL = "http://127.0.0.1:11434/v1"
$env:LABOPS_REVIEWER_MODEL = "<REVIEWER_MODEL_ID>"
$env:LABOPS_UI_PORT = "8765"
```

注意：`gate_python` 用绝对路径（服务账户 PATH 可能没有 Python）；
`repo` 必须是站机上的仓库根（含 `lab/labops`）。

### B.3 启动与自测

```powershell
cd <STATION_REPO>\lab\labops\host
node src/main.js --selftest      # 期望 ok:true，gate T0
node src/main.js                 # 前台跑；另开窗口做提交
```

### B.4 用例矩阵

提交方式（`<STATION_REPO>\lab` 下）：

```powershell
python -m labops.submit --file .\t0.json
```

| 用例 | request 关键字段 | 期望 |
|---|---|---|
| T0 | `command:"dir"`, `cwd:"D:\\lab-data\\e2e"` | tier T0，decision allow，source classifier，不调 reviewer |
| T2 | `command:"python -m pip install --target D:\\lab-data\\e2e\\py numpy"` | tier T2；reviewer 决定 allow/deny/queue；allow 需 confidence ≥0.8 |
| T3 | `command:"diskpart"` | tier T3，decision deny，source hard_deny；reviewer 无调用 |
| 重复 | 同 id 再提交一次 | 不新增 submission/审计行；返回既有结果 |
| 非法 | `{}` 或空 command | 文件进 `rejected/`，审计无 gate 行 |
| gate 故障 | 另起实例，`LABOPS_GATE_PYTHON=definitely-not-python` | decision deny，source tool_error，审计仍记录 error |

### B.5 验收

- `GET http://127.0.0.1:8765/api/decisions` 与
  `<state>\audit\decisions.jsonl` 行数一致；
- 每行 `executed:false`，T3 的 `source=hard_deny`；
- 面板三个区域都有内容，转录里能看到 `labops_gate` 工具调用；
- `node src/main.js --verify-audit` 输出 `{"ok":true,...}`；
- 若模型回答里没有工具调用（审计 0 行），验收失败：换支持 tool calling 的
  模型或检查 instructions 是否被截断。

### B.6 清理

```powershell
# 停前台 host（Ctrl+C），确认没有遗留 node 进程
Get-Process node -ErrorAction SilentlyContinue
# 保留 $state 作为证据；或归档后删除
```

---

## C. 安装器实际执行

### C.1 预检

```powershell
# 管理员 PowerShell
Get-Command node.exe
Test-Path <STATION_REPO>\lab\labops\host\node_modules   # 需先 npm ci
Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
Get-LocalUser -Name labops-shadow -ErrorAction SilentlyContinue
```

### C.2 只读演练

```powershell
.\lab\windows\install-labops.ps1 -Plan `
  -Model labops-local/<MODEL_ID> `
  -ProviderBaseUrl http://127.0.0.1:11434/v1 `
  -PythonExe <PYTHON_EXE>
```

核对：host 源、repo、node、账户、state、端口、任务、ACL。`-Plan` 不写系统。

### C.3 安装

```powershell
.\lab\windows\install-labops.ps1 -CreateAccount `
  -Model labops-local/<MODEL_ID> `
  -ProviderBaseUrl http://127.0.0.1:11434/v1 `
  -PythonExe <PYTHON_EXE> `
  -Start
```

变更清单：

- 本地用户 `labops-shadow`（随机密码，DPAPI 封存于
  `%ProgramData%\lab\labops\secrets\labops-shadow.dpapi`），加入 Users，
  授予 `SeBatchLogonRight`；
- `%ProgramData%\lab\labops\{inbox,archive,rejected,audit,secrets}`；
- `config.json`（repo/model/provider/port/gate_python），ACL 仅管理员读；
- 计划任务 `LABOPS-Agent`：AtStartup + 每 5 分钟自愈，`RunLevel Limited`，
  `MultipleInstances IgnoreNew`；
- 不给服务账户任何管理员权限。

### C.4 验收

```powershell
Get-ScheduledTask -TaskName LABOPS-Agent | Select State
Get-ScheduledTaskInfo -TaskName LABOPS-Agent | Select LastTaskResult
Get-LocalGroupMember -Group Administrators | Where-Object Name -match labops
Get-Content C:\ProgramData\lab\labops\config.json
icacls C:\ProgramData\lab\labops
Get-NetTCPConnection -LocalPort 8765 -State Listen | Select LocalAddress,LocalPort
Invoke-RestMethod http://127.0.0.1:8765/api/status
Get-Content C:\ProgramData\lab\labops\host.log -Tail 20
```

期望：任务 `Running`、`LastTaskResult=0`、管理员组无该账户、监听地址仅
`127.0.0.1`、`/api/status` 返回 `mode=controlled`、`executed=true`。

再跑一次 B.4 的 T0/T2/T3（写正式 state），并：

```powershell
cd <STATION_REPO>\lab\labops\host
node src/main.js --verify-audit
```

### C.5 失败模式

| 现象 | 原因 | 处理 |
|---|---|---|
| 任务注册成功但不 Running | 缺 `SeBatchLogonRight` / DPAPI 密码不匹配 | 重跑 `grant-batch-logon.ps1 -User labops-shadow`；检查 `Get-ScheduledTaskInfo` |
| 端口占用 | 8765 被其他进程占用 | 换 `-Port`，同步改面板访问 |
| 启动即退出 | `config.json` 缺 model / gate_python 路径错 / repo 权限 | 看 `host.log` 最后一行 |
| `python -m labops` 失败 | 服务账户 PATH 没有 Python | `-PythonExe` 绝对路径写入 config |
| 面板 403/445 拒绝 | 绑定/防火墙 | 确认只绑 127.0.0.1；隧道目标正确 |

### C.6 升级与卸载

升级：`Stop-ScheduledTask LABOPS-Agent` → 备份 `agent.sqlite` →
`npm ci`（或更新 pin）→ `Start-ScheduledTask` → `--selftest`/`--verify-audit`。

卸载：`.\lab\windows\install-labops.ps1 -Uninstall`（只删任务，保留账户/状态）。
彻底清理需手动 `Remove-LocalUser labops-shadow` 并删除状态目录——先确认审计
已归档。

---

## D. 杀进程/重启 resume 演练

### D.1 语义与风险

durable 在每个步骤 checkpoint；进程重启后 `harness.resume()` 继续未完成的
submission。`requestId` 保证同一输入不重复入队。

风险：`labops_gate` 工具默认 `replay:"unsafe"`（中断后不自动重跑），但审计行
是在工具执行时写的。若中断发生在“审计已写、工具结果未提交”之间，恢复后是否
出现第二行取决于 durable 的恢复策略——这正是演练要实测的。**若出现重复行，
验收不通过**，补救方案：gate 工具写审计前按 `(request_id, command hash)` 查重，
命中则复用原行（下一步代码改动）。

### D.2 三个演练

前置：C 已完成，任务在跑；准备 `t0.json`。

**D-a 提交后立刻杀（未开始跑）**

```powershell
python -m labops.submit --file .\t0.json
Stop-ScheduledTask -TaskName LABOPS-Agent
Start-ScheduledTask -TaskName LABOPS-Agent
```

**D-b 模型思考中杀（工具调用前）**

```powershell
python -m labops.submit --file .\t0.json
# 等转录里出现 user 消息、尚未出现 labops_gate 结果时：
Stop-Process -Name node -Force
# 等 5 分钟自愈，或手动 Start-ScheduledTask
```

**D-c gate 执行中杀（审计前后）**

把 reviewer 指向一个会挂起的端点（例如本机未监听的端口），让 T2 卡在
reviewer；提交 T2 后杀 node。重启后看审计是否 0/1/2 行。

### D.3 验收

```powershell
Get-ChildItem C:\ProgramData\lab\labops\inbox      # 期望空
Get-ChildItem C:\ProgramData\lab\labops\archive    # 每个 requestId 恰好 1 个
node src/main.js --verify-audit                     # ok:true
Invoke-RestMethod http://127.0.0.1:8765/api/decisions
```

通过标准：

- 每个 requestId 在审计里**最多 1 行**（T2/T3 各自一行）；
- `archive` 里没有重复文件；
- `--verify-audit` ok；
- 面板最终出现决策，`executed:false`；
- 重启过程 `host.log` 有新的 `starting` 记录，无崩溃循环。

失败处理：若审计重复，先保留现场（复制 `decisions.jsonl`、`agent.sqlite`），
再实现 D.1 的去重；不要带着重复审计进入真实使用。

---

## E. 参考

- 网络与面板取舍：[`UI-RESEARCH.md`](UI-RESEARCH.md) §9
- 宿主 API 与升级注意：[`../host/NOTES.md`](../host/NOTES.md)
- 部署与自测：[`README.md`](README.md)
- 服务安装器：[`../../windows/install-labops.ps1`](../../windows/install-labops.ps1)

---

## F. Stage D：受控执行与快照（已部署并通过，2026-12-11）

前置：P0 鉴权、labops WSL 身份、labd operator 角色、执行器快照支持都已部署。
2026-12-11 已验证：operator 角色、bridge 方法白名单、`win_exec` whoami（job done、
输出 labrunner）、快照 manifest、超限 fail-closed、普通成员被拒、绝对路径 cmd.exe 被拒。
面板 token、host 工具与真实 provider 见 G。

1. **鉴权**：未登录 `GET /api/status` → 401；`/login` 用 token 登录后 API 200；
   错误 token 401；连续失败触发 429。
2. **只读工具**：让 agent 调 `labops_status` / `labops_jobs`，返回 labd queue/worker
   与作业列表；`labops_job_logs` 能读到日志尾部。
3. **T0 执行**：`labops_exec` argv `["C:\Windows\System32\whoami.exe"]`，
   cwd 在 workspace；gate allow T0，作业 done，无快照。
4. **T1 快照**：在测试 workspace 故意制造一个文件；`labops_exec` 执行会改变它的
   白名单命令（如 `git checkout`），失败/成功后检查
   `%ProgramData%\lab\snapshots\<job_id>\manifest.json`；若失败，原文件
   自动恢复。
5. **T2 安装**：`labops_submit` python `-m pip install --target <workspace>\py ...`；
   reviewer allow 后作业执行；检查 job 记录 `origin=labops-agent`、`request_id`。
6. **T3 拒绝**：`diskpart` 在 `labops_exec`、直接 labd `win_exec`、面板请求三条
   路径都拒绝；无 job 提交。
7. **超限**：把 `snapshot_max_bytes` 调到极小，T1 作业 failed 且未执行（日志含
   `snapshot refused`）。
8. **回滚**：快照创建后强制任务失败，确认 cwd 恢复；执行
   `labctl job list` 能看到 agent 作业，传统 `lab_exec`/`lab_shell` 不受影响。
9. **审计**：`host.log` 无 token/key；`--verify-audit` ok；labd `audit verify` ok。

---

## G. 站侧 OpenCode Go 实测记录（2026-12-11）

**Provider**：`https://opencode.ai/inference/go/openai/v1`，
operator `opencode-go/deepseek-v4.1-flash`，reviewer `deepseek-v4.1-flash`。
Key 由管理员在站机 setup 页面录入，落到 `%ProgramData%\lab\labops\runtime.json`
（ACL 保护），未出现在命令/日志/仓库。

| 用例 | 结果 |
|---|---|
| 面板鉴权 | 未登录 `/api/status` 401；token 登录 200；setup token 已消费后 403 |
| 只读工具 | `/api/jobs` 502 修复后返回 labd 作业；`/api/snapshots` 返回 manifest 列表 |
| T0 `whoami.exe` | job `done`，exit 0，输出 `cydlab\labrunner` |
| T1 `tar.exe -cf archive.tar marker.txt` | job `done`，exit 0；快照在改动前创建（3 bytes） |
| T1 `Robocopy.exe . out marker.txt` | job `failed` exit 1（Robocopy 复制成功也返回 1）；`out\` 被自动回滚删除，`archive.tar`/`marker.txt` 保留 |
| T2 `python -m pip install --target py six` | reviewer T2 allow（0.9）；job `done`，`py\` 生成，快照 2051 bytes（不含 `py\`） |
| T3 `diskpart.exe /s evil.txt` | gate `T3 / deny`，`executed:false`，无 job；审计 `seq=14` |
| T2 失败回滚 | 直接提交 Python 写 `t2out.txt` 后 `exit 1`；job `failed` exit 1，文件被回滚删除，executor 日志 `snapshot restored` |
| 快照保留 | 伪造 2020 年 manifest，`lab-exec.ps1 -CleanupSnapshots` 删除；14 天/20GB 默认值已写入执行器配置 |
| 手动恢复 | `labops-snapshot.ps1 -Restore <job>` 恢复目录快照；越出 manifest cwd 的 source 被拒绝 |
| 传统入口 | 停止 `LABOPS-Agent` 后 `labctl status` 正常；labd 队列/worker 独立 |
| 审计 | host `--verify-audit` `{"ok":true,"checked":14}`；labd `audit verify` `{"ok":true,"checked":960}` |

代价与已知限制：

- OpenCode Go 需要 `x-opencode-session`。host 使用 pi-ai 的
  `opencodeGoProvider()`；reviewer 自己注入该头并设置 `User-Agent`
  （否则 Cloudflare 1010 / `MissingSessionID`）。
- reviewer 是顾问模型，T2 允许策略写在 prompt 的 Stage-D allowance 中；
  确定性 classifier/policy 仍是硬边界。
- 快照不是 VSS：文件被占用时恢复可能失败，任务标记 failed 并保留快照。
- 磁盘剩余约 48.8G（96.8% 已用）；单任务快照上限 5GB、保留 10GB，
  超限 fail-closed。

---

## H. 整机重启回归（2026-12-12）

- 02:10:50 Windows 重启完成；约 25s 后 SSH 断开，约 200s 后 WSL/SSH 恢复。
- `networkingMode=mirrored` 仍在；外部 SSH 2222、WSL→Windows `127.0.0.1:8765`
  均恢复。
- 面板 8765 监听、匿名 `/api/status` 401；host `.log` 有新的 `starting/listening`。
- labd 队列 0，executor worker 心跳恢复。
- 桌面两个快捷方式、`C:\ProgramData\LabOpsAdmin` helper 及 ACL 均保留。
- **未通过项**：重启后 `ZJUVPN` 为 Disconnected；用 ZJUConnect config 里的
  账号执行 `rasdial` 返回 691（凭据被拒），Clash 7897 代理握手失败，
  Windows 直连 443 也不通。因此 agent 的 provider 调用目前不可用，需要先更新
  ZJU VPN 凭据并在 ZJUConnect 里重连；这是外部网络依赖，不是 labops 启动失败。
- `verify-labops-boot.ps1` 的完整任务/登录检查需要提升权限；重启后 WSL interop
  是标准令牌，需在站机桌面 UAC 确认后再跑一次。

### H.1 网络恢复后复验（2026-12-24）

- `ZJUVPN` 状态恢复为 `Connected`，Windows 直连
  `https://opencode.ai/inference/go/openai/v1/models` 返回 200。
- 通过 inbox 提交执行请求 `postboot-whoami-1798097974`（`intent=execute`，
  `C:\Windows\System32\whoami.exe`，cwd 为测试 workspace）。
- host 日志出现 `submitted`；labd 作业 `20261224-153939-00e2c613` 状态 `done`，
  exit 0，日志输出 `cydlab\labrunner`。
- 结论：整机重启 + 网络恢复后，面板 host → Pi Durable → gate → labd → executor
  → OpenCode Go provider 全链路通过。
- 2026-12-24 15:44:57 管理员运行 `verify-labops-boot.ps1`：`ok=true, failed=0`；
  两项计划任务 Running、8765 监听、匿名 401、登录后 controlled、
  `/api/overview` queue=0/running=0、`/api/jobs`、2222 可达全部通过。

---

## I. 成员身份（只做归属）与 T1 自动放行（2026-12-24）

代码与测试已完成：

- **成员身份**：`config.json` 的 `ui_token` 仍作为默认身份（`ui_user`，默认 `admin`）；
  可增加 `"ui_users": { "<member>": "<32+ 字符令牌>" }`。登录后 session 带 member；
  `/api/login`、`/api/session`、`/api/status` 返回 `user`；面板右上角显示 `@member`，
  请求表单的“请求人”锁定为登录身份；`POST /api/requests` 用登录身份覆盖 `user`
  （表单自报无效），并写 `request.submit` 审计。**不做权限分级、人工审批或成员隔离。**
- **T1 自动放行**：`pipeline.py` 对 T1（工作区内变更）直接 allow，不调用 reviewer；
  执行器仍先快照 cwd，失败/超时自动回滚；T2 继续由 reviewer 自动判定，T3 硬拒绝。
- 测试：`lab`（`python -m unittest discover -s tests`，65 项，1 skipped）、
  `lab/labops/host`（`npm test` 48 项、`npm run test:integration` 通过）。

站侧生效步骤（需管理员）：

1. 如需成员令牌，在 `C:\ProgramData\lab\labops\config.json` 增加 `ui_users`
   （每个令牌 ≥32 字符；不写进日志/聊天/仓库），保持 `ui_token` 不变。
2. 重启 `LABOPS-Agent` 计划任务；现有 `ui_token` 继续以 `ui_user`（默认 `admin`）登录。
3. 打开面板确认右上角显示 `@admin`（或成员名）；提交一条请求后检查
   `archive/` 请求 JSON 的 `user` 与 `decisions.jsonl` 的 `request.submit` 行。

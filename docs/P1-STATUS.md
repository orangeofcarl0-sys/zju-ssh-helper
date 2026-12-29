# P1 状态快照（2026-12-02；2026-12-29 复核）

> **这是什么**：工作站编排层 P1 的**状态快照**与实测记录，不是长期操作手册。
> 第 1–7 节保留 2026-12-02 的实测记录；§8 已按当前项目语义（自由、自动、最少约束
> 与最少人员介入）和 labops Stage D / lab-enroll / lab-mail 现状重新复核（2026-12-29 增补自助开户与规则邮件桥状态）。
> 长期事实见 [`../lab/README.md`](../lab/README.md)、[`../lab/deploy/README.md`](../lab/deploy/README.md)、
> [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)；身份策略见
> [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)。
>
> 版本：`labd 0.1.0` / `lab-mcp 0.6.1` / 客户端 `v1.5.1`。
> 本页中的主机、账户、路径均用占位符；真实值只在私有 `group/`。

---

## 1. 已上线并验证

| 能力 | 证据 |
|---|---|
| `labd` 控制面 | `/opt/lab/bin/labd`，systemd `labd.service`，SQLite `/var/lib/labd/labd.db` |
| 队列/调度 | submit → queued → admitted → running → done；跨用户/GPU/超时/取消 |
| Python 执行 | `labrunner` + `LAB-Executor`，`python -c print(777)` → `done exit=0`，日志 `777` |
| Conda 环境 | `labrunner` 可读已授权环境，`conda-ok`，`done exit=0` |
| 超时 | MATLAB 作业 `timeout 60s`，Job Object 杀掉，容量回到 0/28 |
| 取消 | 长作业 heartbeat 返回 cancel → 整棵进程树终止 → `canceled exit=1` |
| MATLAB | 在 `labrunner` 下挂起（许可证绑定管理员交互账户）；`labctl run matlab` 转发到 legacy worker，实测 `matlab-ok` |
| 连续作业/自愈 | 任务指向 `lab-exec-launcher.ps1`；连续两个 Python 作业（111/222）均 `done`，任务保持 `Running` |
| SSH 传输 | Windows `ssh -N -L <动态空闲端口>:/run/labd-exec/exec.sock` → WSL Unix socket → labd（端口每次连接现选） |
| MCP MVP | `lab-mcp/`（0.2.0 基线；0.3.0 工作区；0.4.0 扩工具；0.5.0 直连 + `lab_shell`，0.6.0 `win_argv`，0.6.1 GUI/COM 边界）；`initialize` / `tools/list` / 工具调用 |
| MCP 工作区上下文 | 0.3.0：`initialize.instructions` 带个人工作区；`lab_job` 省略 `cwd` 时默认 `LAB_WORKSPACE`，`project_id` 按工作区首段推断 |
| MCP 扩展工具 | 0.4.0：`lab_exec`、`lab_put`/`lab_get`、可选 `lab_ssh`；`labd status` 增 `python_base`；实测 put→exec→get 与中文输出 |
| 直连与文件夹 | 0.5.0：`lab_ssh` 默认开启，新增 `lab_shell`（tmux）；安装器写 `~/.ssh/config` 的 `Host lab`；`LAB_DISABLE_SSH=1` 收紧；SSHFS/rsync 文档化 |
| Windows 命令 | 0.6.0：`lab_exec.win_argv`，以 `labrunner` 非管理员运行 Windows CLI；实测 cmd/PowerShell/exit code；机器级安装仍归管理员 |
| GUI/COM 边界 | 0.6.1：`initialize.instructions` 明确 SolidWorks 等 GUI COM 需交互式会话；labrunner session 0 不可用；实测 legacy worker + 补丁脚本打开总装 `OpenDoc6` 0/0、22 引用 0 缺失 |
| 兜底管理员 | 随机密码（DPAPI 封存）、需要密码、登录界面隐藏 |
| 权限 | `labexec` 系统账户 + 强制命令；`labrunner` 非管理员 + SeBatchLogonRight |

---

## 2. 2026-11-30 加固（已部署并实测）

| 项 | 变化 | 验证状态 |
|---|---|---|
| 客户端密码 | 不再写 `%TEMP%\*.cmd` / `logs\kernel-cmd.txt`；runner 从 DPAPI 解出后只注入子进程环境 | 含 `&`/空格/`%` 的密码全链实测 |
| 参数引号 | 新增 `ConvertTo-CmdArg`（CommandLineToArgvW 规则） | 冒烟 6 条断言 |
| SOCKS 自动拉起 | `sshpipe.cs` 指向 `zju-ssh.ps1`，等待 60s→300s | 静态回归 |
| 就绪判定 | 要求日志在本次启动之后更新；人工认证硬上限 300s | 静态回归 |
| 单实例 | `Local\ZJU-SSH-UP` 互斥；GUI 停止按钮在 up 期间可用 | 静态回归 |
| GUI 密码框 | `TextBox` → `PasswordBox`；`-CheckXaml` 自测 | 冒烟（XAML 解析 + 控件名） |
| labd 重启 | 启动对账 admitted→queued、running→lost；executor 上报后认领回 running | 演练：`lost`(+2s) → `done`(+62s)，日志含 survived |
| executor 重连 | 重连即会话重置 + 会话号（旧长轮询不能偷作业） | 单测 + 实测 |
| 输出 | 256 KB 分块；断开时延迟补发；>32 MB 头尾截断 | 5 MB：5,488,890 字节，末行 699999 |
| 保留策略 | jobs 30 天 / events 14 天 / 最近 200 条；`lost` 不删 | `test_retention.py` |
| 边界 | 移除未校验的 `container` kind；执行器脚本对 `labrunner` 只读 | 单测 + 安装器审查 |
| 可移植 | install-wsl 参数化；`lab-exec.json`；`provision-workstation.ps1`；`known_hosts` 失败即中止 | `--dry-run`/`-Plan` + 实装 |
| 沙箱 | 拆成 `labd.service.d/90-hardening.conf`，`--harden/--no-harden` | 9.6 → 5.8 MEDIUM，服务正常 |
| 任务自愈 | `LAB-Executor` 加 5 分钟重复触发器；`-Start` 校验 Running | 安装器实跑 |
| secedit | 按名字或 `*SID` 幂等判断；追加时补 `*` 前缀 | 已授权时短路成功 |
| 文档 | `tools/doc-lint.ps1` 接入 CI；修过期路径与口径 | doc-lint 0 失败 |

---

## 3. 单仓库与公开计划

- `lab-mcp/` 顶层化（与 `client/` 平级），版本 **0.6.1**：`LAB_HOST`/`LAB_USER`/`LAB_KEY`
  必填，`LAB_WORKSPACE`/`LAB_PYTHON`/`LAB_DISABLE_SSH`/`LAB_XFER_MB` 可选；
  代码里不再有真实地址/账户/密钥路径。
- 私有信息收进 `group/`（gitignore）：真实 host/port、精确 denylist、运维记录；
  仓库只提交 `group.example/` 模板。
- 公开镜像 `zju-ssh` 已删除，不再提供历史 Release；本仓库当前 **public**（2026-12-01）。
- 公开前审计：工作树文本 **0 blockers**、截图已移除、全部 Git 历史无私有值
  （2026-12-01）；真机运维记录在私有 `group/ops/`，不再入库。
- CI 的 `public-privacy` 已改为阻断；公开前最后重跑
  `tools/public-privacy.ps1` 与 `client/release/release-gate.ps1`。

---

## 4. 已知问题

**执行器偶发以 code 2 自行结束**（launcher 日志 `executor exited ... code=2`，
无 TRAP/CATCH）。已做四层处理：

1. **不再拖死 launcher**：执行器是 launcher 的**子进程**，launcher 被杀时执行器继续服务；
2. **不会起第二个**：执行器持有 `logs\executor.lock` 排他锁，新 launcher 检测到孤儿只监督；
3. **作业不白丢**：交付后未上报 `started`（`pid IS NULL`）的作业在重连/心跳超时时**重排**
   （`retries<2`）；已上报过 `started` 的作业随会话结束标记 `lost`；
4. **下次死亡可定位**：进程终止审计已开（4689）；执行器注册 `PowerShell.Exiting` 探针；
   launcher 每 10 秒记录子进程存活与退出码。

最近观察窗口（04:13–04:18，5 分钟）执行器稳定；此前间隔为 53s / 70s / 260s。
NTFS 140（外接盘硬件错误）已排除，与 lab 无关。

**尚未验证**：二次认证全流程（需校外 + 真实短信）；第二台机器安装。

---

## 5. 实测踩到的坑（已在代码/脚本中修复）

1. **Windows OpenSSH 9.5p2 不实时转发重定向 stdin**（只到 EOF）→ 放弃 stdio JSON-RPC。
2. **WSL localhost 转发 (`wslrelay.exe`) 抢占 TCP 端口** → 改为 Unix socket + SSH
   streamlocal 转发；不再监听 WSL 127.0.0.1 TCP。
3. **OpenSSH 拒绝非属主可读的私钥** → key 属主设为 `labrunner`，ACL 只留
   labrunner/Administrators/SYSTEM，移除继承的管理员账户。
4. **计划任务 `LogonType=Password` 需要 SeBatchLogonRight** → `grant-batch-logon.ps1`
   写入本地安全策略；否则任务“Ready 但永不执行”。
5. **`New-LocalUser` 可能留下“密码非必需”** → `net user /passwordreq:yes`。
6. **`Register-ScheduledTask -Principal` 不能与 `-Password` 并用** → 用
   `-User/-Password/-RunLevel`。
7. **`Start-Process` 在批处理登录下会卡住** → 执行器用 `Process.Start` +
   `ReadToEndAsync`。
8. **`WaitForExit()` 被异步输出处理器卡住** → 不做无超时等待；输出在结束时收集。
9. **`timeout_sec` 未入库** → 增加 `jobs.timeout_sec` 字段 + 迁移。
10. **`reap_stale` 退排队列时未归还 used_cpu** → worker 卡在 28/28；已重置。
11. **labd 重启后 TCP 半关闭不触发 EOF** → `ReadLineAsync().Wait(45s)` 应用层超时，
    超时即重连。
12. **PowerShell 脚本无 BOM 时中文乱码/引号解析失败** → 全部 UTF-8 with BOM。
13. **Task Scheduler 在 action 退出后可能停在 Ready** → 任务指向
    `lab-exec-launcher.ps1`，脚本退出/抛错后 5s 自动重启。
14. **`systemctl stop/restart labd` 会因 `Requires` 停掉 `labd-exec-tcp`**，Unix
    socket 消失，执行器循环 `Wait` 错误 → unit 加 `PartOf=labd.service`；运维用
    `systemctl restart labd labd-exec-tcp`。
15. **固定本地端口会卡在 TIME_WAIT/被旧隧道占用** → 执行器每次连接动态选空闲端口。
16. **MCP stdio 在 Windows Python 默认按本地代码页（GBK）写 stdout** → `lab_mcp.py`
    改为二进制 stdio + ASCII JSON 转义（`ensure_ascii=True`）。
17. **Codex 桌面版的 MCP 入口在“设置 → 插件 → MCP 服务器”**，不是“连接”页；
    图形化添加最终仍写入 `~/.codex/config.toml` 的 `[mcp_servers.lab]`。
18. **Clash Verge / mihomo 开 TUN 会留下 `verge-mihomo` 入站 Block 规则**：
    Windows 防火墙 Block 优先于 Allow，SSH Allow 规则全部失效；回环自测正常、
    外部一律 timeout。处理：
    ```powershell
    # 只给 22/2222 开口，其余端口维持全封
    Get-NetFirewallRule -DisplayName 'verge-mihomo' |
      Where-Object { (($_ | Get-NetFirewallPortFilter).Protocol) -eq 'TCP' } |
      ForEach-Object { $_ | Get-NetFirewallPortFilter | Set-NetFirewallPortFilter `
        -LocalPort @('1-21','23-2221','2223-65535') }
    ```
    Clash 重启 TUN 会重建规则，靠计划任务 `LAB-ClashSSHGuard`（SYSTEM，开机 +
    每分钟）自动重挖；脚本 `lab/windows/clash-ssh-guard.ps1`，安装
    `lab/windows/install-clash-ssh-guard.ps1`，日志
    `C:\ProgramData\lab\logs\clash-ssh-guard.log`。
19. **以太网“配着 IP 但链路断开”比防火墙更隐蔽**：`Get-NetIPAddress` 有地址、
    路由表有默认路由，但 `Get-NetIPInterface` 的 `ConnectionState` 不是 `Connected`。
    现象是网关能 ping、主机全黑、tracert 最后一段哑掉。排查顺序应先
    `Get-NetAdapter` 看 `Status`/`LinkSpeed`，再怀疑防火墙。同理，双默认路由
    （WLAN + 以太网）时若 WLAN metric 更小，回程会从无线跑掉。
20. **从 Git Bash 用行内环境变量启动 `lab_mcp.py` 会污染配置**：MSYS 会把
    `LAB_REMOTE_CLIENT=/opt/lab/bin/labd-client` 改写成
    `C:/Program Files/Git/opt/lab/bin/labd-client`，于是报
    “labd 调用失败：No such file or directory”。测试时加
    `MSYS2_ENV_CONV_EXCL='*'`，或改用 PowerShell / Codex 启动。

---

## 6. MATLAB 限制（已知，P1 接受）

MATLAB 的在线/命名用户许可证绑定管理员的交互账户；以 `labrunner` 启动时无输出挂起
（30s 诊断复现）。因此：

- `labctl run matlab` 默认走 legacy worker，有独立单队列；
- `labd` 对普通成员拒绝 `kind=matlab`；管理员可用 `LAB_MATLAB_BACKEND=labd` 覆盖；
- 若后续换成网络/并发许可证，可切回 `LAB_MATLAB_BACKEND=labd`。

---

## 7. 生产路径

```text
WSL:
  /opt/lab/bin/{labd,labd-client,labd-exec-bridge,labd-exec-tcp,labctl}
  /opt/lab/lib/labd/
  /opt/lab/etc/labd.json
  /var/lib/labd/labd.db
  /run/labd/labd.sock              (0666, uid 校验)
  /run/labd-exec/exec.sock         (0660 labexec, SSH streamlocal 目标)
  systemd: labd.service, labd-exec-tcp.service

Windows:
  <LAB_HOME_WIN>\{lab-exec.ps1,LabExecNative.cs,ssh\,logs\,jobs\}
  <LAB_HOME_WIN>\secrets\{labrunner.dpapi,labadmin.dpapi}
  计划任务: LAB-Executor (labrunner, Password, Limited, AtStartup)
            action = lab-exec-launcher.ps1（循环拉起 lab-exec.ps1）
  labrunner: 非管理员, Users 组, 批处理登录权
  labadmin: 本地管理员, 随机密码, 登录界面隐藏
  labexec: WSL 系统账户, 无 sudo, 无 shell（forced command）
```

---

## 8. 仍未做（2026-12-29 复核）

### 保留为运维待办

1. 成员账户 sudo 收窄与一人一钥迁移（进度与细节只在私有 `group/ops`）。
2. 第二台工作站的完整安装演练；§4 的“二次认证全流程（校外 + 真实短信）”也仍待验证。

### 条件触发，暂不排期

3. MATLAB 独立 typed runner：`labctl run matlab` 的 legacy worker 已可用，许可证又绑定
   管理员交互账户；只有换成网络/并发许可证或 legacy worker 不够用时再评估。
4. 自助 enrollment：2026-12-29 已实现 `lab/enroll` 一次性邀请自助开户（管理员签一次邀请码，
   系统自动建账户/写公钥/备工作区/发包并写 `known_hosts`；见 [`../lab/enroll/README.md`](../lab/enroll/README.md)）。
   原有管理员手工开户流程（`MCP-ADMIN-RUNBOOK.md` §2.1–§2.8）保留为兜底。更远的
   `lab-keyctl` / `lab_key` MCP 工具仍未排期。2026-12-29 另部署 `lab/mail` 规则邮件桥
   （Agent Mail CLI + 私有白名单邀请/FAQ 自动回信 + 待办归档；见
   [`../lab/mail/README.md`](../lab/mail/README.md)），名册与 FAQ 由站机 root-only 配置维护。

### 旧 P2 清单不再作为规划（按新语义收敛）

- `lab-guard` 本地拦截、软配额、回收站：增加事前约束/审批，与“自由、自动、最少约束与
  最少人员介入”冲突，不排期。
- restic/VSS 系统级快照：labops 明确不做 VSS/沙箱；T1/T2 使用 cwd 文件级快照 + 失败回滚，
  不排期。
- notify/反向唤醒、watchdog、审计锚点：属于运维增强，不阻塞当前使用；需要时单独立项
  评估，不再挂在本路线下。

---

## 9. 回滚

- 禁用 `LAB-Executor`，恢复旧 `LAB-JobWorker` 与 legacy `labctl` 即可回到旧路径。
- `labd` 不修改用户数据；停止服务不影响旧 worker。
- `labadmin` 密码封存在 DPAPI；如需回退，管理员可解密后重置。
- 部署脚本的前置备份与 `--no-harden` 回滚见
  [`../lab/deploy/README.md`](../lab/deploy/README.md)。

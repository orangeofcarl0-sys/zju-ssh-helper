# P1 状态 — 2026-11-14（生产已切换）

> 身份/密钥/兜底管理员协定：
> [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)。
> 组员配置/使用指南：
> [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)。

## 已上线并验证

| 能力 | 证据 |
|---|---|
| `labd` 控制面 | `/opt/lab/bin/labd`，systemd `labd.service`，SQLite `/var/lib/labd/labd.db` |
| 队列/调度 | submit → queued → admitted → running → done；跨用户/GPU/超时/取消 |
| Python 执行 | `labrunner` + `LAB-Executor`，`python -c print(777)` → `done exit=0`，日志 `777` |
| Conda 环境 | `labrunner` 可读 `lstm_env`，`conda-ok`，`done exit=0` |
| 超时 | MATLAB 作业 `timeout 60s`，Job Object 杀掉，容量回到 0/28 |
| 取消 | 长作业 heartbeat 返回 cancel → 整棵进程树终止 → `canceled exit=1` |
| MATLAB | 在 `labrunner` 下挂起（许可证绑定 `a`）；`labctl run matlab` 自动转发到旧 `LAB-JobWorker`（`a`），实测 `matlab-ok` |
| 连续作业/自愈 | 任务指向 `lab-exec-launcher.ps1`；连续两个 Python 作业（111/222）均 `done`，任务保持 `Running` |
| SSH 传输 | Windows `ssh -N -L 17869:/run/labd-exec/exec.sock` → WSL Unix socket → labd |
| MCP MVP | `initialize` / `tools/list` / `lab_workstation` / `lab_job list` / `lab_plan` |
| 兜底管理员 | `labadmin` 已设随机密码（DPAPI 封存）、`需要密码 Yes`、登录界面隐藏 |
| 权限 | `labexec` 系统账户 + 强制命令；`labrunner` 非管理员 + SeBatchLogonRight |

## 实测踩到的坑（已在代码/脚本中修复）

1. **Windows OpenSSH 9.5p2 不实时转发重定向 stdin**（只到 EOF）→ 放弃 stdio JSON-RPC。
2. **WSL localhost 转发 (`wslrelay.exe`) 抢占 TCP 端口** → 改为 Unix socket + SSH
   streamlocal 转发；不再监听 WSL 127.0.0.1 TCP。
3. **OpenSSH 拒绝非属主可读的私钥** → key 属主设为 `labrunner`，ACL 只留
   labrunner/Administrators/SYSTEM，移除继承的 `a`。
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
13. **Task Scheduler 在 action 退出后可能停在 Ready，不再执行** → 任务指向
    `lab-exec-launcher.ps1`，脚本退出/抛错后 5s 自动重启。
14. **`systemctl stop/restart labd` 会因 `Requires` 停掉 `labd-exec-tcp`**，Unix
    socket 消失，执行器循环 `Wait` 错误 → unit 加 `PartOf=labd.service`；运维用
    `systemctl restart labd labd-exec-tcp`。
15. **固定本地端口会卡在 TIME_WAIT/被旧隧道占用** → 执行器每次连接动态选空闲端口。
16. **MCP stdio 在 Windows Python 默认按本地代码页（GBK）写 stdout**，Codex 按
    UTF-8 解析中文工具描述失败，表现为 `timed out awaiting tools/list after 30s`
    → `lab_mcp.py` 0.1.1 改为二进制 stdio + ASCII JSON 转义（`ensure_ascii=True`）。
17. **Codex 桌面版的 MCP 入口在“设置 → 插件 → MCP 服务器”**，不是“连接”页；
    图形化添加最终仍写入 `~/.codex/config.toml` 的 `[mcp_servers.lab]`。
18. **Clash Verge / mihomo 开 TUN 会留下 `verge-mihomo` 入站 Block 规则**
    （TCP/UDP，`LocalPort=Any`，`RemoteAddr=Any`）。Windows 防火墙里 **Block 优先
    于 Allow**，`SSH 限源`、`ZJU-WSL-SSH-2222` 两条 Allow 全部失效：回环自测
    22/2222 正常，外部一律 timeout。关 TUN 不会删这两条。处理：
    ```powershell
    # 只给 22/2222 开口，其余端口维持全封
    Get-NetFirewallRule -DisplayName 'verge-mihomo' |
      Where-Object { (($_ | Get-NetFirewallPortFilter).Protocol) -eq 'TCP' } |
      ForEach-Object { $_ | Get-NetFirewallPortFilter | Set-NetFirewallPortFilter `
        -LocalPort @('1-21','23-2221','2223-65535') }
    ```
    Clash 重启 TUN 会重建规则，靠计划任务 **`LAB-ClashSSHGuard`**（SYSTEM，开机 +
    每分钟）自动重挖，脚本 `lab/windows/clash-ssh-guard.ps1`，安装
    `lab/windows/install-clash-ssh-guard.ps1`，日志 `C:\ProgramData\lab\logs\clash-ssh-guard.log`。
    任务只改名字以 `verge-mihomo` 开头的 TCP Block 规则，不碰其它软件。
19. **以太网“配着 IP 但链路断开”比防火墙更隐蔽**：`Get-NetIPAddress` 有
    `192.0.2.10`、路由表有 `0.0.0.0/0 → 10.98.32.1`，但
    `Get-NetIPInterface` 的 `ConnectionState` 不是 `Connected`。现象是网关能 ping、
    主机全黑、tracert 最后一段哑掉。排查顺序应先 `Get-NetAdapter` 看
    `Status`/`LinkSpeed`，再怀疑防火墙。同理，双默认路由（WLAN + 以太网）时若
    WLAN metric 更小，回程会从无线跑掉，表现完全一样。
20. **从 Git Bash 用行内环境变量启动 `lab_mcp.py` 会污染配置**：MSYS 会把
    `LAB_REMOTE_CLIENT=/opt/lab/bin/labd-client` 的值改写成
    `C:/Program Files/Git/opt/lab/bin/labd-client` 再传给 Python，MCP 于是报
    “labd 调用失败：No such file or directory”，看起来像代码 bug。测试时加
    `MSYS2_ENV_CONV_EXCL='*'`，或改用 PowerShell / Codex 启动（它们不做改写）。

## MATLAB 限制（已知，P1 接受）

MATLAB 的在线/命名用户许可证绑定交互账户 `a`；以 `labrunner` 启动时无输出挂起
（30s 诊断复现）。因此：

- `labctl run matlab` 默认走旧 `LAB-JobWorker`（`a`），有独立单队列；
- `labd` 对普通用户拒绝 `kind=matlab`；管理员可用 `LAB_MATLAB_BACKEND=labd` 覆盖；
- 若后续换成网络/并发许可证，可切回 `LAB_MATLAB_BACKEND=labd`。

## 生产路径

```
WSL:
  /opt/lab/bin/{labd,labd-client,labd-exec-bridge,labd-exec-tcp,labctl}
  /opt/lab/lib/labd/
  /opt/lab/etc/labd.json
  /var/lib/labd/labd.db            (当前为干净生产库；测试库备份 labd.db.test-20261114)
  /run/labd/labd.sock              (0666, uid 校验)
  /run/labd-exec/exec.sock         (0660 labexec, SSH streamlocal 目标)
  systemd: labd.service, labd-exec-tcp.service

Windows:
  C:\ProgramData\lab\{lab-exec.ps1,LabExecNative.cs,ssh\,logs\,jobs\}
  C:\ProgramData\lab\secrets\{labrunner.dpapi,labadmin.dpapi}
  计划任务: LAB-Executor (labrunner, Password, Limited, AtStartup)
            action = lab-exec-launcher.ps1（循环拉起 lab-exec.ps1）
  labrunner: 非管理员, Users 组, 批处理登录权
  labadmin: 本地管理员, 随机密码, 登录界面隐藏
  labexec: WSL 系统账户, uid 999, 无 sudo, 无 shell（forced command）
```

## 仍未做

1. `labusers` 仍是 `NOPASSWD: ALL`；一人一钥未应用（`lab/deploy/harden-sudoers.sh` 已备）。
2. 各用户 `~/bin/labctl` 仍指向旧 `Public/Tools/labctl.sh`；尚未切到 `/opt/lab/bin/labctl`。
3. `lab-users.sh --set-key` 未实现；成员账户仍共用旧 key（`a` 除外）。
4. MATLAB 的独立 `a` 执行通道仍是旧 worker（非 labd 队列）；P2 可做 typed MATLAB runner。
5. P2：lab-guard/回收站、软配额、notify/反向唤醒、watchdog、审计锚点、restic/VSS。

## 回滚

- 禁用 `LAB-Executor`，恢复 `LAB-JobWorker` 与 `Public/Tools/labctl.sh` 即可回到旧路径。
- `labd` 不修改 `/mnt/d` 用户数据；停止服务不影响旧 worker。
- `secure-labadmin.ps1` 的密码封存在 `C:\ProgramData\lab\secrets\labadmin.dpapi`；
  如需回退，管理员可解密后重置。

# 部署：第二台工作站 / 重装

> **受众**：工作站管理员。
> **目标**：不读源码，只按这一页把新机器装到「能提交作业」。
> **前提**：本仓库已 clone；命令默认在**仓库根**执行。
> **最后核对**：2026-11-30（`labd 0.1.0`）。机器相关的值全部用占位符，
> 真实值从私有 `group/private.md` 取。

---

## 0. 前置（本仓库不负责安装）

| 依赖 | 检查 |
|---|---|
| WSL2 + systemd | `wsl -e systemctl is-system-running` → `running` |
| WSL 内 sshd 在 2222 | `ss -ltn \| grep 2222` |
| Windows OpenSSH | `C:\Windows\System32\OpenSSH\ssh.exe` 存在 |
| Python / conda / MATLAB | 记下真实路径，下一步要传 |
| 管理员账户 | `<ADMIN_USER>` 在 WSL 存在，`id -u` 可解析 |

> 端口 2222 的转发/防火墙不在本脚本里；见 §3。

---

## 1. WSL 控制面

### 1.1 先干跑

```bash
sudo bash lab/deploy/install-wsl.sh --dry-run \
  --admin-user <ADMIN_USER> \
  --lab-root "<DATA_ROOT>" \
  --lab-root-windows '<DATA_ROOT_WIN>' \
  --python-base '<PYTHON_BASE>' \
  --python-envs '<CONDA_ENVS>' \
  --matlab '<MATLAB>'
```

确认打印出的 `labd.json`：

- `lab_root` / `lab_root_windows` 是同一数据根的两种视角；
- `policy.allowed_roots` 包含 `<DATA_ROOT_WIN>`、`<LAB_HOME_WIN>`、`<DATA_ROOT>`、`/tmp`；
- `admin_uid` 是 `<ADMIN_USER>` 的 uid（由 `id -u` 解析，不是写死的名字）；
- `python.base` / `python.envs` / `matlab` 是 Windows 路径。

### 1.2 正式安装

```bash
sudo bash lab/deploy/install-wsl.sh \
  --admin-user <ADMIN_USER> \
  --lab-root "<DATA_ROOT>" \
  --lab-root-windows '<DATA_ROOT_WIN>' \
  --python-base '<PYTHON_BASE>' \
  --python-envs '<CONDA_ENVS>' \
  --matlab '<MATLAB>'
```

首次装可加 `--ensure-group --enable-sshd`；已有 `labd.json` 要重写时加
`--force-config`（会先备份）。

### 1.3 自检

```bash
/opt/lab/bin/labd-client --call hello '{}'
/opt/lab/bin/labd-client --call status '{}'
systemctl --no-pager status labd labd-exec-tcp
```

`hello` 应返回 `"ok": true`；`status` 应有 `states`/`workers`/`disk`。
此时 `workers` 可能为空——Windows 执行器还没装。

### 1.4 沙箱加固（可选）

加固是**可拆卸 drop-in**，不在主 unit 里：

- `--harden` 写入 `/etc/systemd/system/labd.service.d/90-hardening.conf`；
- `--no-harden` 删除；不带则保持现状。

内容：`ProtectSystem=strict`，只允许写 `/var/lib/labd`、`/var/log/labd`、`/run/labd`，
`/opt/lab` 变只读。回滚：

```bash
sudo bash lab/deploy/install-wsl.sh --no-harden
sudo systemctl restart labd labd-exec-tcp
```

---

## 2. Windows 执行器

```powershell
# 先看它准备做什么（不改系统）
.\lab\windows\install-labexec.ps1 -Plan -AdminUser <ADMIN_USER> -LabHome <LAB_HOME_WIN>

# 真正安装（管理员 PowerShell）
.\lab\windows\install-labexec.ps1 -AdminUser <ADMIN_USER> -LabHome <LAB_HOME_WIN> -Start
```

要点：

- `-AdminUser` 是 ACL 授权对象，默认当前用户；**不要写死某个账户名**。
- 安装器写 `<LAB_HOME_WIN>\lab-exec.json`（WSL 地址/端口/账户/worker id），
  执行器和 launcher 都读它。
- `known_hosts` 由安装器 `ssh-keyscan` 生成；**失败会直接报错中止**。
- `labrunner` 对执行器脚本只有读权限，只有 `jobs\` 和 `logs\` 可写。
- 任务带 **5 分钟重复触发器**；launcher 被杀后最多 5 分钟自动恢复（运行中不会起第二个）。
- 执行器是 launcher 的**子进程**，持有 `logs\executor.lock` 排他锁。
- 安装器会强制回收孤儿进程；升级前确认没有作业在跑。
- 卸载：`install-labexec.ps1 -Uninstall`（只停任务、删任务；账户/目录/密钥保留）。

---

## 3. 外部入口（2222）

```powershell
.\lab\windows\provision-workstation.ps1 -Plan          # 看
.\lab\windows\provision-workstation.ps1 -InstallTask   # 设置 + 注册开机自愈
```

它把 `0.0.0.0:2222` 转发到当前 WSL IP，并在开机时重跑（WSL 换 IP 后规则不会失效）。
防火墙来源限制是独立变更；真实规则名/网段见私有 `group/private.md`。

---

## 3.1 规则邮件桥（可选，lab-mail）

在已部署 `lab-enroll` 的站机上，可再装 `lab-mail`（WSL systemd，root）让专用
Agent Mail 邮箱按白名单名册自动回复开户/新设备邀请与 FAQ，其余邮件只归档待办：

```bash
sudo bash lab/deploy/install-mail.sh --dry-run --mailbox '<AGENT_MAILBOX_ADDRESS>'
sudo bash lab/deploy/install-mail.sh --mailbox '<AGENT_MAILBOX_ADDRESS>'
```

安装后需要在站机 root 下完成一次 Linux `agently-cli` OAuth 授权，并编辑私有
`/etc/lab/mail-policy.json`；先以 `observe` 观察 `pending/`，再切 `active`。细节与
安全边界见 [`../mail/README.md`](../mail/README.md)。**不要使用 Windows 用户 `a` 的 CLI
登录态**——WSL 其他用户可以经 Windows interop 复用它。

---

## 4. 验收（必须全过）

### 4.1 从另一台机器 SSH

```bash
ssh -p 2222 <LAB_USER>@<LAB_HOST> 'echo ok'
```

### 4.2 提交真实作业

```bash
/opt/lab/bin/labctl submit '{
  "kind":"python",
  "argv":["<PYTHON_BASE>","-c","print(12345)"],
  "cwd":"<DATA_ROOT_WIN>/Public",
  "class":"cpu",
  "timeout_sec":60,
  "resources":{"cpu_slots":1,"mem_mb":512,"gpu":0}
}'
```

拿到 `job_id` 后：

```bash
/opt/lab/bin/labctl job logs <JOB_ID>
```

期望：`done`、退出码 0、日志 `12345`。

### 4.3 重启演练（以前最容易漏）

1. 提交一个 60 秒作业；
2. 作业跑着时：

   ```bash
   sudo systemctl restart labd labd-exec-tcp
   ```

3. 期望：重启后作业变 `lost`（error 含 `labd restarted`）；作业跑完后执行器重连，
   上报 `pendingFinish`，状态直接变 `done`，日志含 `survived`。

为什么不是 `lost → running → done`：执行器在作业期间**不重连**（连接断了只置
`connected=false`），要等作业结束回到主循环才 `Connect()`，此时先发 `finished`
再发 `reconcile`。所以常见路径是 `lost → done`。只有当执行器在作业**还在跑**时
重连（例如网络抖动后主动重连），才会经 `reconcile` 认领回 `running`。两条路径都算通过。

---

## 5. 回滚

| 改动 | 回滚 |
|---|---|
| systemd 加固 | `install-wsl.sh --no-harden` + restart |
| labd 配置 | 用 `labd.json.bak-<时间戳>` 还原，再 restart |
| Windows 执行器 | `install-labexec.ps1 -Uninstall`，再恢复旧任务 |
| 端口转发 | 删除 `provision-workstation.ps1` 注册的计划任务/规则 |
| 成员访问 | 先停执行器，再按管理员手册回收 key |

`labd` 不修改用户数据；停止服务不影响旧 worker（如果还在）。

---

## 6. 排错顺序

1. `labd-client --call status` —— 控制面活着吗？
2. `systemctl status labd labd-exec-tcp` —— 两个服务都起来了吗？
3. `Get-ScheduledTask LAB-Executor` —— State 是 Running 吗？
4. `<LAB_HOME_WIN>\logs\lab-exec.log` / `lab-exec-crash.log` —— 连不上还是命令失败？
5. `netsh interface portproxy show v4tov4` —— 2222 指向的 IP 还是当前 WSL IP 吗？
6. `Get-NetFirewallRule` / `LAB-ClashSSHGuard` —— 是不是 Block 规则压掉了 Allow？

---

## 7. 已知不覆盖

- `/etc/sudoers.d` 不碰；`harden-sudoers.sh` 单独评审、单独执行。
- 成员开户推荐用 `lab-enroll` 一次性邀请自助（`lab/deploy/install-enroll.sh`，见
  [`../enroll/README.md`](../enroll/README.md)）；未部署或需人工处理时按
  [`../../docs/MCP-ADMIN-RUNBOOK.md`](../../docs/MCP-ADMIN-RUNBOOK.md) 手工执行。
- Anaconda / MATLAB / 显卡驱动需自行安装。
- 防火墙来源收窄、RVPN/Tailscale 接入不在本页；见
  [`../../docs/NETWORK-ACCESS-RESEARCH.md`](../../docs/NETWORK-ACCESS-RESEARCH.md)。

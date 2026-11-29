# 部署（第二台工作站 / 重装）

目标：**不读源码、只按这一页**就能把一台新机器装到「能提交作业」。
所有机器相关的值都是参数，不再藏在脚本里。

## 0. 前置（本仓库不负责安装）

| 依赖 | 检查 |
|---|---|
| WSL2 + systemd | `wsl -e systemctl is-system-running` → `running` |
| WSL 内 sshd 在 2222 | `ss -ltn \| grep 2222` |
| Windows OpenSSH | `C:\Windows\System32\OpenSSH\ssh.exe` 存在 |
| Python / conda / MATLAB | 记下真实路径，下一步要传 |

## 1. WSL 控制面

先干跑，确认 `labd.json` 是你要的：

```bash
sudo bash lab/deploy/install-wsl.sh --dry-run \
  --admin-user <本机管理员> \
  --lab-root "/mnt/d/lab-data" \
  --python-base 'D:\ProgramData\anaconda3\python.exe' \
  --python-envs 'C:\Users\<用户>\.conda\envs' \
  --matlab 'D:\Program Files\Matlab\bin\matlab.exe'
```

确认后去掉 `--dry-run`。首次装加 `--ensure-group --enable-sshd`；
已有 `labd.json` 时要重写加 `--force-config`（会先备份）。

装完自检：

```bash
/opt/lab/bin/labd-client --call hello '{}'
/opt/lab/bin/labd-client --call status '{}'
systemctl --no-pager status labd labd-exec-tcp
```

> 沙箱加固是**可拆卸 drop-in**，不在主 unit 里：
> `--harden` 写入 `/etc/systemd/system/labd.service.d/90-hardening.conf`，
> `--no-harden` 删除；不带则保持现状。
> 加固内容：`ProtectSystem=strict`，只允许写 `/var/lib/labd`、`/var/log/labd`、`/run/labd`，
> 同时 `/opt/lab` 变只读（代码不能被改）。
>
> 回滚：`sudo bash lab/deploy/install-wsl.sh --no-harden` → `systemctl restart labd`。
> 若只想临时关掉：`sudo rm /etc/systemd/system/labd.service.d/90-hardening.conf
> && sudo systemctl daemon-reload && sudo systemctl restart labd`。

## 2. Windows 执行器

```powershell
# 先看它准备做什么（不改系统）
.\lab\windows\install-labexec.ps1 -Plan -AdminUser <管理员> -LabHome D:\lab

# 真正安装（管理员 PowerShell）
.\lab\windows\install-labexec.ps1 -AdminUser <管理员> -LabHome D:\lab -Start
```

要点：
- `-AdminUser` 是 ACL 授权对象，默认当前用户。**不要再出现写死的 `a`。**
- 安装器会写 `$LabHome\lab-exec.json`（WSL 地址/端口/账户/worker id），执行器和 launcher 都读它。
- `known_hosts` 由安装器 `ssh-keyscan` 生成；**失败会直接报错中止**，不会再"装成功但连不上"。
- `labrunner` 对执行器脚本只有读权限，只有 `jobs\` 和 `logs\` 可写 —— 作业不能改执行器代码。
- 任务带 **5 分钟重复触发器**：launcher 万一被外部终止，最多 5 分钟自动恢复（运行中不会起第二个）。
- 执行器是 launcher 的**子进程**，并持有 `logs\executor.lock` 排他锁：
  - launcher 被杀 → 执行器继续服务，新 launcher 检测到孤儿只监督、不重复启动；
  - 安装器会**强制回收孤儿进程**（`Stop-ScheduledTask` 够不到父进程已死的执行器），
    所以升级前请确认没有作业在跑。
- 安装器停任务后会**等旧进程真正退出**再启动，并校验 `State=Running`；不会出现"注册成功但没起来"。
- 卸载：`install-labexec.ps1 -Uninstall`（只停任务、删任务；账户/目录/密钥保留，会打印清单）。

## 3. 外部入口（2222）

```powershell
.\lab\windows\provision-workstation.ps1 -Plan          # 看
.\lab\windows\provision-workstation.ps1 -InstallTask   # 设置 + 注册开机自愈
```

它会把 `0.0.0.0:2222` 转发到当前 WSL IP，并在开机时重跑（WSL 换 IP 后规则不会失效）。

## 4. 验收（必须全过）

```bash
# 从另一台机器
ssh -p 2222 <成员>@<工作站IP> 'echo ok'
```

```bash
# 提交一个真实作业
/opt/lab/bin/labctl submit --kind python --cwd '/mnt/d/lab-data/Public' \
  --argv 'D:\ProgramData\anaconda3\python.exe' -c 'print(12345)'
/opt/lab/bin/labctl job logs <job_id>
```

再做一次**重启演练**（这是以前最容易漏的）：

1. 提交一个 60 秒作业；
2. 作业跑着时 `sudo systemctl restart labd`；
3. 期望：重启后作业变 `lost`（error 含 `labd restarted`）；作业跑完后执行器重连，
   上报 `pendingFinish`，状态直接变 `done`，日志含 `survived`。

> 为什么不是 `lost → running → done`：执行器在作业期间**不重连**（连接断了只是置
> `connected=false`），要等作业结束回到主循环才 `Connect()`，此时先发 `finished`
> 再发 `reconcile`。所以常见路径是 `lost → done`。只有当执行器在作业**还在跑**的
> 时候重连（例如网络抖动后主动重连），才会经 `reconcile` 认领回 `running`。
> 两条路径都算通过。

## 5. 已知不覆盖

- `/etc/sudoers.d` 不碰（`harden-sudoers.sh` 单独跑，且当前 P1 未收窄）。
- 成员开户没有脚本：`useradd` + `usermod -aG labusers` + 手工追加 `authorized_keys`。
- Anaconda / MATLAB / 显卡驱动 需自行安装。

## 6. 排错顺序

1. `labd-client --call status` —— 控制面活着吗？
2. `systemctl status labd labd-exec-tcp` —— 两个服务都起来了吗？
3. `powershell Get-ScheduledTask LAB-Executor` —— State 是 Running 吗？
4. `C:\ProgramData\lab\logs\lab-exec.log` / `lab-exec-crash.log` —— 连不上还是命令失败？
5. `netsh interface portproxy show v4tov4` —— 2222 指向的 IP 还是当前 WSL IP 吗？

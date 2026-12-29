# lab/ — 工作站编排层

> **受众**：工作站管理员/维护者。
> **目标**：解释站侧组件、数据流、运行不变量，并给出最小验证命令。
> **部署/重装**：看 [`deploy/README.md`](deploy/README.md)；
> **组员接入**：看 [`../docs/MCP-ONBOARDING-MANUAL.md`](../docs/MCP-ONBOARDING-MANUAL.md)；
> **身份策略**：看 [`../docs/MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](../docs/MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)。
>
> **最后核对**：2026-11-30（`labd 0.1.0`）。

---

## 1. 定位

- `<DATA_ROOT>` 是唯一主工作区；软性管理，不迁移、不做硬隔离。
- `labd`（WSL，root）负责队列、策略、事件、审计、清道夫。
- Windows 执行器（非管理员 `labrunner`）通过 SSH 主动向 `labd` 拉取作业，
  用 Job Object 执行。
- `lab-mcp`（成员本机，仓库根 [`../lab-mcp/`](../lab-mcp/)）负责本地资源探测、
  放置决策和 MCP 工具面。

```text
成员机器                          工作站
ZCode/Claude/Codex                Windows
  └ lab-mcp ── ssh ─────────────►  lab-exec (labrunner, 非管理员)
       (Python stdlib)              └ Job Object → Python / MATLAB
                                  WSL (systemd)
                                    labd (root, SQLite, Unix socket)
                                    ├ labd-client (每用户)
                                    ├ labd-exec-tcp (labexec, /run/labd-exec/exec.sock)
                                    └ lab-guard（未规划）
```

关键点：

- Windows 执行器用 `ssh -N -L <每次连接新选的空闲端口>:/run/labd-exec/exec.sock`
  建 **SSH streamlocal** 隧道，本地 `TcpClient` 连该端口，再进 labd 的 Unix socket。
  - **端口不是固定的**：`LocalPort = 0` 时由 `Get-FreePort` 现选。
  - **不走 stdin/stdout**：Windows OpenSSH 9.5p2 不会实时转发重定向 stdin。
  - **不让 `labd-exec-tcp` 监听 127.0.0.1 TCP**：WSL 的 `wslrelay.exe` 会把它暴露到
    Windows 并占用本地端口，既冲突又绕过 SSH 认证。
- labd 用 `SO_PEERCRED` 取 uid；MCP 用成员自己的 SSH key，没有额外 token/端口。
- 作业是 typed job（`python` / `matlab` / `shell`）；普通成员不能提交任意命令。
- **MATLAB 例外**：许可证绑定管理员交互账户，在 `labrunner` 下会无输出挂起。
  `labctl run matlab` 自动转发到 legacy worker；Python/其他作业走 labd + labrunner。
  可通过 `LAB_MATLAB_BACKEND=labd` 覆盖（仅限许可证问题解决后）。

---

## 2. 组件

| 路径 | 作用 |
|---|---|
| `labd/` | 控制面：配置、SQLite、调度、策略、执行器注册、审计、保留策略 |
| `bin/labd` | 控制面入口（`--config` / `--db` / `--socket` / `--log-dir` / `--version`） |
| `bin/labd-client` | 成员 RPC 客户端（`--call METHOD JSON` / `--stdio` / `--selftest`） |
| `bin/labd-exec-bridge` | `labexec` 的 forced command，转发到执行器 socket |
| `bin/labd-exec-tcp` | Unix socket 桥/服务（`/run/labd-exec/exec.sock`） |
| `bin/labctl` | 管理员/成员 CLI（status/run/job/usage/envs/submit/audit） |
| `bin/labops-bridge` | WSL `labops` 身份的 SSH 强制命令桥（方法白名单） |
| `bin/lab-enroll-admin` | 自助开户服务/管理员 CLI 入口（invite/list/revoke/status/serve） |
| `bin/lab-mail` | 规则邮件桥 CLI 入口（serve/once/status/pending/check-policy） |
| `enroll/` | 一次性邀请自助开户：HTTPS 登记服务 + 成员脚本 `lab_enroll.py`（见 `enroll/README.md`） |
| `mail/` | Agent Mail 规则邮件桥：白名单邀请/FAQ 自动回信 + 待办归档（见 `mail/README.md`） |
| `labops/` | 常驻运维 Agent：gate + Pi Durable 宿主 + 受控执行/快照（Stage D；见 `labops/README.md`） |
| `windows/` | 执行器、安装器（含 `install-labops.ps1`、桌面快捷方式 `install-labops-shortcut.ps1` / `install-labops-config-shortcut.ps1`、手动快照恢复 `labops-snapshot.ps1`、重启验收 `verify-labops-boot.ps1`）、WSL 网络切换（`apply-wsl-mirrored.ps1`）、计划任务、防火墙守护、盘点 |
| `deploy/` | WSL/Windows 部署脚本、systemd unit、`install-labops-identity.sh` |
| `tests/` | 策略/调度/恢复/保留/审计单测 |

---

## 3. 数据与路径

| 项 | 位置 |
|---|---|
| 共享数据根（WSL） | `<DATA_ROOT>` |
| 共享数据根（Windows） | `<DATA_ROOT_WIN>` |
| 公共区 | `<DATA_ROOT>/Public` |
| 控制面配置 | `/opt/lab/etc/labd.json` |
| SQLite | `/var/lib/labd/labd.db` |
| 控制面 socket | `/run/labd/labd.sock`（0666，uid 校验） |
| 执行器 socket | `/run/labd-exec/exec.sock`（0660 `labexec`） |
| 作业日志 | `/var/log/labd/jobs/<job_id>.log` |
| Windows lab home | `<LAB_HOME_WIN>`（默认 `C:\ProgramData\lab`） |

---

## 4. 最小验证

以下命令假设已经部署到 `/opt/lab`。日常先看控制面：

```bash
/opt/lab/bin/labd-client --call hello '{}'
/opt/lab/bin/labd-client --call status '{}'
systemctl --no-pager status labd labd-exec-tcp
```

**开发自测**（不写 `/opt/lab`，用临时 DB/socket）：

```bash
cd lab
python3 bin/labd --config labd/config.example.json \
  --db /tmp/labd-test.db --socket /tmp/labd.sock --log-dir /tmp/labd-logs
```

另一个终端：

```bash
cd lab
export LABD_SOCKET=/tmp/labd.sock
python3 bin/labd-client --call hello '{}'
python3 bin/labd-client --call submit '{
  "kind":"python",
  "argv":["D:\\Python\\python.exe","-c","print(12345)"],
  "cwd":"/tmp",
  "class":"cpu",
  "timeout_sec":30,
  "resources":{"cpu_slots":2,"mem_mb":1024,"gpu":0}
}'
python3 bin/labd-client --call job.list '{"limit":5}'
```

注意：

- 临时 labd 没有执行器，作业会停在 `queued`；这只验证提交/策略/队列。
- 客户端 uid 必须是 `admin_uid`，或是 `labusers` / `labmembers` 组成员，否则
  `hello` 返回「未知 uid」；开发时把 `config.example.json` 的 `admin_uid` 改成当前
  uid，或把当前用户加入 `labmembers`（无 sudo）。
- `LABD_SOCKET` 必须指向临时 socket；默认是生产路径 `/run/labd/labd.sock`。

生产环境的执行器自测：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows\lab-exec.ps1 -SelfTest -LabHome <LAB_HOME_WIN>
powershell -NoProfile -ExecutionPolicy Bypass -File windows\lab-exec.ps1 -Once -LabHome <LAB_HOME_WIN>
```

---

## 5. 部署

完整步骤见 [`deploy/README.md`](deploy/README.md)。要点：

```bash
# WSL：先干跑，确认 labd.json
sudo bash lab/deploy/install-wsl.sh --dry-run \
  --admin-user <ADMIN_USER> \
  --lab-root "<DATA_ROOT>" \
  --lab-root-windows '<DATA_ROOT_WIN>' \
  --python-base '<PYTHON_BASE>' \
  --python-envs '<CONDA_ENVS>' \
  --matlab '<MATLAB>'
```

```powershell
# Windows：先看计划，再安装
.\lab\windows\install-labexec.ps1 -Plan -AdminUser <ADMIN_USER> -LabHome <LAB_HOME_WIN>
.\lab\windows\install-labexec.ps1 -AdminUser <ADMIN_USER> -LabHome <LAB_HOME_WIN> -Start
```

安装脚本还处理：`labrunner` 的「密码必需」标志、`Users` 组、私钥属主/ACL
（OpenSSH 拒绝非属主可读）、`StopOnIdleEnd=false`。漏掉 `grant-batch-logon.ps1`
时任务会显示 Ready 但永不执行。

成员 MCP 配置不在本文手写：连接参数集中在私有 `group/config.local.json`，
由安装器生成客户端配置。见 [`../lab-mcp/README.md`](../lab-mcp/README.md)。

---

## 6. 运行不变量

1. **两个 systemd 服务**：`labd.service` 与 `labd-exec-tcp.service`。`labd` 重启会因
   `PartOf` 带走 TCP 桥；运维用 `systemctl restart labd labd-exec-tcp`。
2. **socket 权限**：`/run/labd/labd.sock` 0666 但按 `SO_PEERCRED` 校验 uid；
   `/run/labd-exec/exec.sock` 0660，只给 `labexec`/SSH 隧道。
3. **执行器主动拉取**：工作站不向 Windows 推作业；Windows 通过 SSH 连 WSL。
4. **单执行器串行**：`max_jobs=1`；长作业会挡住后面的人。
5. **作业路径**：执行器在 Windows 上，`cwd`/`argv` 必须是 Windows 路径。
6. **MATLAB 例外**：legacy worker，独立单队列。
7. **代码只读**：执行器脚本对 `labrunner` 只读；`/opt/lab` 不归成员所有。

---

## 7. 盘点与测试

WSL 只读盘点：

```bash
sudo -n bash bin/lab-inventory
```

报告：

- 敏感明细：`/var/lib/lab/reports/<timestamp>/`（root 0700）
- 脱敏摘要：`<DATA_ROOT>/Public/Scratch/reports/<timestamp>/summary.md`

Windows 侧（非管理员可运行，管理员项会标注 denied）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File windows/lab-inventory.ps1
```

单测：

```bash
cd lab
python -m unittest discover -s tests -v
```

---

## 8. 约定

- 不提交任何私钥、密码、真实凭据；`deploy/keys/` 只放公钥与说明。
- 不在 `Public/Tools` 放可执行源码；部署到 `/opt/lab`（WSL）与
  `<LAB_HOME_WIN>`（Windows）。
- **PowerShell 脚本必须保存为 UTF-8 with BOM**。PS 5.1 会把无 BOM 的 UTF-8 当 ANSI，
  中文会变乱码并破坏引号解析。
- 每个阶段结束有验收门；未过不进入下一阶段。

# 管理员运行手册：开户、发钥、回收与分发

> **受众**：工作站管理员。
> **目标**：把一名新成员从「没有账户」带到「能提交第一个作业」，并能安全地轮换、回收。
> **权威性**：本文件是**管理员操作步骤**的唯一事实源。身份策略见
> [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)；
> 工具与作业字段见 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)；站侧部署见
> [`../lab/deploy/README.md`](../lab/deploy/README.md)。
>
> **私有值**：真实主机、账户名、路径、主机指纹、精确 denylist 只放在私有仓库
> `zju-ssh-group` 的 `private.md`（clone 到 `group/`，主仓库 gitignore）。
> 本文件一律使用 `<LAB_HOST>`、`<LAB_USER>`、`<DATA_ROOT>` 等占位符。
>
> **最后核对**：2026-12-02（`labd 0.1.0` / `lab-mcp 0.6.1`）。命令若与现场输出不符，
> 以现场为准并回改本文件。

---

## 0. 不变量（先读，违反就不要继续）

1. **私钥永不离开成员设备。** 管理员只接收 `.pub`，不接收、不转存、不打印私钥。
2. **一人一身份，一设备一钥。** 不共用账户、不共用 key、不把成员 key 装到别人账户。
3. **成员账户默认无 sudo。** 不要把新成员加入任何带 `NOPASSWD` 的组；sudo 收窄是独立变更，必须单独评审。
4. **管理员凭据不进 MCP。** `labadmin` / 破窗密码只留在工作站；MCP 配置只有成员自己的 `LAB_USER` 与 `LAB_KEY` 路径。
5. **公开树与私有值分离。** 真实值只进 `group/`；主仓库提交前跑 `tools/public-privacy.ps1`，blocker 必须为 0。

---

## 1. 角色与账户模型

| 角色 | 账户 | 能做什么 | 不能做什么 |
|---|---|---|---|
| 成员 | `<LAB_USER>`（Linux） | SSH 登录、提交/查看自己的作业、读写自己工作区的小文件、读共享数据 | sudo、看别人作业、提交任意 Windows shell、跨成员写入 |
| 管理员 | `<ADMIN_USER>`（Linux/Windows） | 开户、发钥、看全队列、维护 labd | 把管理员密码/key 发给成员 |
| 执行器 | `labexec`（Linux）/ `labrunner`（Windows） | 通过强制命令拉取并执行作业 | 交互登录、改执行器代码 |
| 兜底管理员 | 工作站本地的隐藏账户 | 控制台/服务破窗 | 网络/RDP 登录、进入 MCP 包 |

`labexec` 与 `labrunner` 是服务身份，不是给人用的账户。`publicuser` 是历史共享账户，
**不用于个人任务，也不作为新成员的模板**。

工具边界：`lab_put`/`lab_get` 直连 SSH，只限个人工作区且默认 ≤8MB，**不进 labd 审计**；
`lab_ssh`/`lab_shell` 0.5.0 起默认开启，成员可在自己的 Linux 账户执行命令、维护 tmux 会话。
成员本来就有正常 SSH shell，所以这不是提权，但它绕过 labd 的策略、配额与审计。
要收紧时在成员 MCP env 里设 `LAB_DISABLE_SSH=1`；不要在共享账户上默认开直连。

**文件夹挂载（可选）**：Windows 成员用 SSHFS-Win 前需要一次机器级管理员安装
（WinFsp + SSHFS-Win）；装完后 `net use` 挂载按用户运行，不再需要管理员。
管理员可以在受管机器上批量装；没有管理员的 BYOD 机器退到 `ssh lab` +
`rsync`/`tar`，不要为此给成员开管理员权限。

部署顺序（先在一台样本机验证，再铺开）：

1. 管理员装 WinFsp + SSHFS-Win（winget/MSI 均可），重启一次；
2. 把 `<DATA_ROOT_WIN>` 转成 `/mnt/<盘符>/...`，再用该成员的 key 测
   `net use L: \\sshfs.r\<user>@<host>!2222\mnt\<盘符>\<路径>\<user>`；
3. 验证中文文件名、断线重连、`git status` 这类大量小文件操作；
4. 确认无误后批量部署；每台机器只需要一次管理员安装；
5. 成员只挂个人工作区；Public 用只读方式或 `ssh lab` 读，不要整盘挂载。

---

## 2. 新成员开通（按顺序打勾）

### 2.0 自助开户（推荐：lab-enroll 一次性邀请）

站机部署 `lab-enroll`（[`../lab/enroll/README.md`](../lab/enroll/README.md)）后，成员可以凭
**一次性邀请码**自助完成开户：管理员只签发邀请码，系统自动建账户、登记公钥、准备个人工作区、
发放组内包与校验值，不设人工审批工单。

1. 确认姓名/学号/用途，确定用户名 `<LAB_USER>`：已有账户则沿用（必须无 sudo）；不存在时由
   系统创建并加入 `labmembers`（无 sudo）。
2. 在站机 WSL 签发邀请，把输出私聊发给成员（邀请等价于一次性开户凭证，不要转发到群里）：

   ```bash
   sudo /opt/lab/bin/lab-enroll-admin invite \
     --name '<姓名>' --student-id '<学号或工号>' --user '<LAB_USER>' --note '<用途>'
   ```

   输出包含邀请码、登记地址、TLS 证书指纹和可直接转发的 `lab_enroll.py` 命令。邀请默认
   72 小时有效、只能使用一次，且只匹配这条邀请绑定的姓名与学号/工号。
3. 成员运行 `lab_enroll.py` 后，系统自动完成 §2.2–§2.7 中的机械步骤：
   - 创建/沿用 `<LAB_USER>`（无 sudo，`labmembers` 组）与其 home、`.ssh`；
   - 复用或创建个人工作区 `<DATA_ROOT_WIN>\<用户名>`；
   - 备份并写入 `authorized_keys`（`no-agent-forwarding,no-X11-forwarding`，600）；
   - 返回用户名、工作区路径、工作站主机指纹；成员端自动下载并校验 `group-*.zip`、解压到
     `lab-enroll-<用户名>/`、把已核对的主机公钥写入本机 `known_hosts`。
4. 管理员用 `sudo /opt/lab/bin/lab-enroll-admin list` 查看登记结果（含设备名与公钥指纹），
   把日期/成员/用户名/设备/指纹/用途补记到私有 `group/ops/LAB-WORKSTATION.md`，按 §9 抽验。
5. 成员按 [`WORKSTATION-HANDBOOK.md`](WORKSTATION-HANDBOOK.md) 第 10–15 页运行
   `install.ps1 -User <LAB_USER> -Test` 并配置 MCP 客户端；无需再回传两条验证输出。

管理命令：`list` 查看邀请与成员，`revoke --id <ID>` / `revoke --code <邀请码>` 撤销未使用邀请，
`status` 查看配置/证书指纹/安装包/主机公钥。登记记录在 `/var/lib/lab/enroll/enroll.sqlite3`，
审计在 `/var/lib/lab/enroll/audit.jsonl`（不含邀请码）。

> 以下 §2.1–§2.8 的手工流程保留为兜底：未部署 `lab-enroll`、成员缺 Python/OpenSSH，或需要
> 人工处理（sudo 收窄、离职回收、异常账户）时使用。

### 2.0.1 邮件自助入口（可选：lab-mail）

部署 [`../lab/mail/README.md`](../lab/mail/README.md) 后，专用 Agent Mail 邮箱可按**私有
白名单名册**处理两类低风险邮件：

- 主题 `[lab-enroll] 新账号` 或 `[lab-enroll] 新增设备`，正文按行填写姓名、学号/工号、
  期望用户名、设备名，匹配名册后生成一次性邀请并只回复原发件人；
- 白名单内发件人的常见咨询：按 root-only FAQ 规则静态回复。

其余邮件（未知发件人、格式不符、换/删密钥、权限/安装请求、附件、诱导性文本等）只写入
`/var/lib/lab/mail/pending/` 待办，不执行邮件内容中的任何指令。策略与 OAuth 凭据只在站机
root-only 路径；真实白名单/邮箱不进公开仓库。启用前先用 `lab-mail-pending` 对应的
`lab-mail pending` 在 `observe` 模式观察，确认后再切 `active` 并打开 `auto_invite`/`faq`。
完整步骤演示与脱敏实机截图见 [`WORKSTATION-HANDBOOK.md`](WORKSTATION-HANDBOOK.md) 第 17 页；
演示或测试用的临时名册条目、演示账户与工作区在测试后要删除，名册恢复后重启 `lab-mail`。

### 2.1 确认身份与命名

- [ ] 确认对方姓名/学号/用途，登记管理员、日期、设备标签。
- [ ] 分配 Linux 用户名 `<LAB_USER>`（小写、无空格、无 `@`）。
- [ ] 确认对方使用哪台设备；**每台设备单独一把 key**。

### 2.2 建账户（无 sudo）

先确认目标组不存在 sudo 权限：

```bash
getent group <GROUP> 2>/dev/null || true
sudo -l -U <LAB_USER> 2>/dev/null || true   # 账户还不存在时会报错，属正常
```

如果打算把成员加入现有的 `labusers` 组，先确认该组没有 sudo 权限；
否则用不含 sudo 的专用组。

> `labd` 把 `labusers` 和 `labmembers` 的成员都识别为普通用户。现场若
> `labusers` 带 `NOPASSWD`（历史部署可能如此），新成员用 `labmembers`；
> 换成其他组名需要同步改 `lab/labd/auth.py`，否则 `hello` 会报「未知 uid」。

建账户（`<GROUP>` 用不含 sudo 的组，例如 `labmembers`；没有就新建一个专用组）：

```bash
sudo groupadd <GROUP> 2>/dev/null || true
sudo useradd -m -s /bin/bash -U <LAB_USER>
sudo usermod -aG <GROUP> <LAB_USER>
```

`useradd` 默认不会给可用密码；成员只用 key。**不要急着 `passwd -l`**：
某些 PAM 配置会把锁定账户的 key 登录一起拒掉。先确认 sshd 已关闭密码认证；
如确需锁定，锁定后立刻让成员用 key 实测。

建完后再次确认**没有任何 sudo 条目**：

```bash
sudo -l -U <LAB_USER>
```

期望：只显示 `User <LAB_USER> is not allowed to run sudo` 或等价输出。
如果出现 `NOPASSWD` / `(ALL)`，**停下来**，先处理 sudoers，不要发 key。

> 历史账户可能仍在某个带 sudo 的组里。不要用「复制旧账户的组」来省事；
> 新账户的组关系要单独核对。

### 2.3 接收并核对公钥

成员在本机生成 key（步骤见 [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) §2），
只把 `.pub` 发给你。收到后：

```bash
# 1) 文件必须恰好一行 ssh-ed25519/ssh-rsa，不能是私钥
grep -c '^ssh-' /tmp/<LAB_USER>-<device>.pub
ssh-keygen -lf /tmp/<LAB_USER>-<device>.pub
```

- [ ] 行数为 1。
- [ ] 指纹与成员在**另一个渠道**（当面/语音/电话）念出的前 8 位一致。
- [ ] 如果对方发来私钥：拒绝，要求重新生成；旧 key 视为已泄露。

### 2.4 写入 authorized_keys

```bash
PUB="$(cat /tmp/<LAB_USER>-<device>.pub)"
BLOB="$(printf '%s\n' "$PUB" | awk '{print $2}')"
[ -n "$BLOB" ] || { echo "公钥格式无效：$PUB" >&2; exit 1; }
HOME_DIR="/home/<LAB_USER>"
GRP="$(id -gn <LAB_USER>)"

sudo install -d -m 700 -o <LAB_USER> -g "$GRP" "$HOME_DIR/.ssh"
sudo touch "$HOME_DIR/.ssh/authorized_keys"
sudo cp -a "$HOME_DIR/.ssh/authorized_keys" \
  "$HOME_DIR/.ssh/authorized_keys.bak-$(date +%Y%m%d-%H%M%S)"

# 用 key 的 base64 blob 去重，避免 options 前缀导致重复追加
if ! sudo grep -qF "$BLOB" "$HOME_DIR/.ssh/authorized_keys"; then
  printf '%s\n' "no-agent-forwarding,no-X11-forwarding $PUB" |
    sudo tee -a "$HOME_DIR/.ssh/authorized_keys" >/dev/null
fi

sudo chown -R <LAB_USER>:"$GRP" "$HOME_DIR/.ssh"
sudo chmod 700 "$HOME_DIR/.ssh"
sudo chmod 600 "$HOME_DIR/.ssh/authorized_keys"
```

权限要点：

- `~/.ssh` 700，`authorized_keys` 600，属主是成员本人。
- 成员 key **不要**加 `restrict`（会禁用 pty/端口转发）或 `command=`（成员需要正常 shell）。
- 服务 key（`labexec`）才用 `command=` / `restrict`；两者不要混用。

### 2.5 让成员先过裸 SSH 与 labd

把下面两条发给成员，让他在自己的机器上执行，并把输出贴回来：

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "echo LAB_OK; id"
```

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" -o IdentitiesOnly=yes -o BatchMode=yes `
    <LAB_USER>@<LAB_HOST> "/opt/lab/bin/labd-client --call hello '{}'"
```

期望：

- 第一条：`LAB_OK`，`uid=<uid>(<LAB_USER>)`，组信息里没有 sudo 组。
- 第二条：JSON 中 `"ok": true`、`"uid"` 是成员自己的 uid。

两条都过，才进入安装器与 MCP 配置。**不要跳过这一步直接发配置模板。**

### 2.6 需要 conda 环境时

执行器以 `labrunner` 运行；成员自己的 conda 环境默认对它不可读。流程：

1. 成员告诉你要用的环境名与路径；
2. 在 **Windows** 上给 `labrunner` 授予该环境的读/执行 ACL（不要给写权限）：

   ```powershell
   icacls "<CONDA_ENVS>\<env>" /grant "labrunner:(OI)(CI)(RX)" /T
   ```

3. 用 `labctl envs` 确认解释器可见；
4. 让成员提交一个最小作业验证（`argv[0]` 指向该环境的 `python.exe`）。

> ACL 的具体继承/所有权取决于现场安装方式；上面是常用写法，执行前先用
> `icacls "<CONDA_ENVS>\<env>"` 看一眼现有权限，避免覆盖。

### 2.7 发放接入包

推荐直接发 `group-<ver>.zip`：一个包内含工具、`group/config.local.json` 和成员文档，
成员解压后 `cd lab-mcp` 安装即可。走公开 Release 时，工具从 Releases 下载，
`config.local.json` 单独私下发，由成员放到 `lab-mcp/` 平级的 `group/`。

无论哪条路线，都要另外告知：

| 内容 | 怎么给 | 注意 |
|---|---|---|
| 身份信息 | `<LAB_USER>`、`<LAB_HOST>:2222` | 不是 Windows 账户名 |
| 主机指纹 | ed25519 指纹前 8 位 | 走第二渠道核对，不要只写在同一条消息里 |
| 文档入口 | 包内 `docs/` 或公开 `docs/` | 让对方先看 Quickstart |
| 校验值 | 包的 SHA256 | group zip 的哈希随包一起发 |
| 工作区 | `workspace_root` 派生或 `-Workspace` 显式给 | 如 `<DATA_ROOT_WIN>\<LAB_USER>`；group zip 不能内置每人路径 |

发放话术见 §8；打包命令见 §4.1；两条路线的逐步说明见
[`RELEASES.md`](RELEASES.md)。

### 2.8 记录

至少记录：

```text
日期 | 成员 | Linux 用户名 | 设备标签 | key 指纹 | 管理员 | 用途/项目
```

当前没有 `lab-keyctl` 自动 registry；用私有 `group/ops` 维护，别把指纹表放进公开仓库。

---

## 3. 新设备、轮换、丢失、离职

### 3.1 新设备

- [ ] 同一成员在新设备生成新 key（新 label）。
- [ ] 按 §2.3–2.4 追加公钥；**不要删除旧设备 key**，除非确认旧设备退役。
- [ ] 让成员用新 key 跑 §2.5 两条验证。
- [ ] 记录新指纹。

### 3.2 轮换

1. 成员生成新 key；
2. 追加新公钥；
3. 验证新 key 能登录、能跑 `labd-client --call hello '{}'`；
4. 从 `authorized_keys` 删除旧指纹对应行（先备份）；
5. 记录轮换日期与原因。

### 3.3 丢设备 / 怀疑泄露

- [ ] 先备份该用户 `authorized_keys`；
- [ ] 按指纹删除对应行（`ssh-keygen -lf` 可逐行列出指纹）；
- [ ] 检查 `labd` 审计/最近登录，确认没有异常作业；
- [ ] 必要时轮换该用户其他 key；
- [ ] 通知本人并记录。

删除单行时不要用模糊匹配；先确认行内容/指纹，再删。

### 3.4 离职 / 回收

- [ ] 取消该用户在跑/排队的作业：

  ```bash
  /opt/lab/bin/labd-client --call job.list '{"state":"queued"}'
  /opt/lab/bin/labd-client --call job.cancel '{"job_id":"<JOB_ID>"}'
  ```

- [ ] 删除该用户全部 key（先备份）；
- [ ] `sudo usermod -L <LAB_USER>` 锁定账户；
- [ ] 确认没有 sudo 条目残留；
- [ ] 数据按组规归档/保留，不擅自删除；
- [ ] 记录：谁、何时、为什么、处理人。

---

## 4. 分发与构建

### 4.1 两种包

| 产物 | 命令 | 内容 | 分发范围 |
|---|---|---|---|
| 公开工具 zip | `tools/build-lab-mcp.ps1` | `lab_mcp.py`、安装器、示例配置、README | 可公开 |
| 组内私有 zip | `tools/build-group.ps1` | `lab-mcp/` + `group/config.local.json` + 成员文档 | 仅组内私聊/私有存储 |

`build-group.ps1` 需要 `group/config.local.json` 存在；生成的 zip 含真实连接信息，
**按秘密处理**：不发群、不放共享盘、不发公开 Release。

### 4.2 公开前审计

```powershell
.\tools\public-privacy.ps1            # blocker 必须为 0
.\tools\public-privacy.ps1 -WarnOnly  # 只报告
```

审计范围是跟踪文件 + 未跟踪但未忽略的文件；`group/` 天然不在其中。
精确规则来自 `group/privacy.local.json`；该文件本身就是私有值，不要复制到主仓库。

> `public-privacy.ps1` **只扫文本**：截图和 Git 历史是盲区。改可见性前另做
> 图片检查与历史审计（`git log -S` / 路径审计），并跑 `release-gate.ps1`。

### 4.3 版本与校验

- `lab-mcp` 版本以 `lab-mcp/lab_mcp.py` 的 `SERVER_INFO` 为准；
- `lab-mcp/SHA256SUMS.txt` 必须与文件一致（`tools/build-lab-mcp.ps1 -UpdateChecksums`）；
- 发 zip 时同时给 `.sha256` 或 `SHA256SUMS.txt`；
- 成员重装前，旧文件会备份成 `.bak-<时间戳>`。

---

## 5. 日常巡检

| 检查 | 命令 | 期望 |
|---|---|---|
| 控制面 | `/opt/lab/bin/labd-client --call status '{}'` | 有 `states`/`workers`/`disk` |
| 服务 | `systemctl --no-pager status labd labd-exec-tcp` | 两个都 `active` |
| 执行器 | `Get-ScheduledTask LAB-Executor` | `Running` |
| 队列 | `labctl status` | 队列/运行数合理 |
| 审计链 | `labctl audit verify` | 校验通过 |
| 磁盘 | `labctl usage` 或 `lab_workstation` | 余量不持续下降 |
| 成员权限 | `sudo -l -U <LAB_USER>` | 无 sudo |

发现执行器反复退出、作业长期 `queued`、磁盘接近满时，先看
[`../lab/deploy/README.md`](../lab/deploy/README.md) §7 与
[`P1-STATUS.md`](P1-STATUS.md) 的已知问题，不要直接重启全部服务。

---

## 6. 破窗与恢复

- 成员 SSH 都进不来时，MCP 也没有身份；走控制台/本地管理员破窗，不用 MCP。
- 兜底管理员账户、密码封存、登录限制的原则见
  [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md) §6。
- 具体账户名、封存路径、恢复步骤只在私有 `group/ops/` 记录；本文件不写。
- 破窗后：修复权限/挂载/服务 → 轮换相关密码/key → 审计 → 记录。

---

## 7. 公开文档不记录的安全债

以下内容**只放私有 `group/ops/`**，不要写进公开文档：

- 仍在使用共享 key 的账户清单与指纹；
- 任何 `NOPASSWD` / sudoers 收窄进度；
- 兜底管理员账户名、密码封存位置；
- 真实主机、账户、路径、主机指纹；
- 具体防火墙规则名与来源网段。

公开文档只写「应该是什么」和「怎么验证」，不写「当前哪台机器还有什么漏洞」。

---

## 8. 发放话术与讲解

### 8.1 群公告 / 私聊（短）

```text
工作站 MCP 接入，四步：

1) 本机生成专用 key（空口令）：
   ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
2) 把 lab_ed25519.pub 发我，并当面/语音核对 SHA256 前 8 位。私钥永远不发。
3) 拿工具和配置，二选一：
   A. 我发你 group-<ver>.zip：解压后 cd lab-mcp，运行
      .\install.ps1 -User <你的Linux用户名>；
   B. 从 GitHub Releases 下载完整包/lab-mcp-0.6.1.zip，把我单独发的
      config.local.json 放到与 lab-mcp/ 平级的 group/，再 cd lab-mcp 安装。
   把生成的 mcp-config.json 合并进客户端，重启。
4) 先跑手册 §5 的两条 SSH 验证，再让 agent 调 lab_workstation。

红线：不共用 key；不把密码/token 放进作业参数；MATLAB 用 labctl run matlab。
文档：docs/MCP-QUICKSTART.md；排错：docs/MCP-MEMBER-GUIDE.md §6。
```

### 8.2 当面讲解（15 分钟）

| 时间 | 内容 | 目的 |
|---|---|---|
| 3 min | 画数据流：agent → 本机 lab-mcp → SSH → labd → 执行器 | 建立「它只是桥」的直觉 |
| 3 min | 三条红线 + 工具集（默认 9 个，含直连） | 先讲边界，再讲功能 |
| 4 min | 演示 `lab_workstation` → `lab_plan` → 提交 `print(123)` → `logs` | 看到完整闭环 |
| 5 min | 每人现场生成 key、发 `.pub`、跑一次 `lab_workstation` | 当场排掉大部分配置错误 |

反复强调一句话：

> **MCP 不代表管理员，只代表你自己；它做的每一件事，都等价于你用 SSH 登录后执行。**

### 8.3 邮件（稍长）

```text
主题：工作站计算队列 MCP 使用说明（请按步骤配置）

工作站已接入 labd 队列，并提供本地 MCP server `lab-mcp`。它让你在
ZCode / Claude Code / Codex 里查看队列、评估本机/远端、提交 Python 作业。

请按《组员接入手册》操作，重点：
1. 每人一把专用 SSH key，私钥只留在自己机器；
2. 只把 .pub 交给管理员，并核对指纹；
3. 先裸 SSH 测试，再配 MCP；
4. 不共用 key，不用共享账户，不放秘密到 argv/env；
5. MATLAB 继续用 `labctl run matlab`。

配置完成后请跑一个 `print(12345)` 冒烟作业，把 job_id 和状态发我确认。
文档：docs/MCP-QUICKSTART.md；支持：<联系人/群>。
```

---

## 9. 管理员验收清单

- [ ] 账户无 sudo，组关系已核对；
- [ ] 公钥指纹已双渠道核对，`authorized_keys` 权限 700/600；
- [ ] 成员本人跑通 `echo LAB_OK; id` 与 `labd-client --call hello '{}'`；
- [ ] `labd` / `labd-exec-tcp` active，执行器在线；
- [ ] 成员能提交并完成一个 `print(12345)` 作业；
- [ ] 需要 conda 的成员已授权并实测；
- [ ] 已发放工具、配置、主机信息、文档；
- [ ] 已记录指纹/日期/管理员；
- [ ] 吊销流程已演练（至少一次）。

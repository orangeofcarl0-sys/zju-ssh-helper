# MCP 身份、密钥与兜底管理员协定（v1.0）

> 状态：已定稿，作为 `lab-orchestrator` P1/P2 的实现依据。
> 日期：2026-11-27。
> 相关文档：`LAB-ORCHESTRATION-PLAN.md`（总体设计）、`docs/P1-STATUS.md`（当前状态）、
> `LAB-WORKSTATION.md`（运维手册）。

> **实现状态（2026-11-30 核对）**
>
> - ✅ 已实现：私钥不经过 MCP（配置只放 `LAB_KEY` 路径）；SSH key 认证；labd 用 `SO_PEERCRED` 认 uid。
> - ⚠️ 与本文不一致：MCP **只有 4 个工具**（`lab_workstation` / `lab_plan` / `lab_job` / `lab_usage`），
>   **没有** `lab_key` / `lab_recover` / `lab_admin`；labd 的 `recover.action` 是返回 `"P2 实现"` 的占位。
> - ⏳ 未实现（P2）：公钥登记流程、一次性 code、SSH CA 短时证书、`labadmin` 破窗自动化。
>
> 阅读时把 §3–§5 当作**目标设计**，不要当成现有能力；验收清单里涉及上述工具的条目当前不可执行。

---

## 0. 一页结论

1. **私钥永不经过 MCP。** 私钥只在用户本机生成和保管；MCP 调用 `ssh`，由 OS 的
   ssh-agent / 密钥文件完成认证。MCP 配置只放路径或 agent 地址，不放密钥内容。
2. **MCP 只做公钥登记（enrollment），不做密钥分发。** 公钥不是秘密；安全点是
   “谁有权给哪个账户加 key”。默认管理员审核，进阶用一次性 code，规模化用 SSH CA
   短时证书。
3. **管理员凭据不进 MCP。** `labd`（root）是唯一特权边界；MCP 通过用户自己的 SSH
   身份调用 `lab_recover`/`lab_admin`，labd 按 uid + 固定 allowlist 执行并审计。
4. **隐藏兜底管理员账户只留在工作站。** `labadmin`/`LAB-Recovery` 用随机密码 +
   DPAPI/TPM 封存，隐藏、拒绝网络/RDP/交互登录，仅供 watchdog 和控制台破窗；
   不放入 MCP 包、配置、仓库或任何用户机器。
5. **多实例用“能力”而不是“共享密码”。** 推荐 per-user 本地 MCP；需要跨机器兜底时
   用短时 capability token、per-machine sealed secret 或 SSH CA，绝不发共享管理员密码。
6. **一人一身份，按设备一钥。** 同一人可以有多把设备 key，但不同人绝不共用私钥；
   `publicuser` 是共享账户，不适用一人一钥（建议禁用其 SSH）。
7. **MCP 救不了“用户已经无法登录”的场景。** 锁死/权限全坏时走控制台破窗或 watchdog，
   不是 MCP。

---

## 1. 术语与信任边界

| 术语 | 含义 |
|---|---|
| **MCP** | 用户本机的 stdio MCP server（`lab-mcp`）；以当前 OS 用户运行，不是共享服务 |
| **labd** | 工作站 WSL 的 root 控制面；Unix socket、SQLite、调度、策略、审计 |
| **agent** | 调用 MCP 工具的 LLM/客户端；能看到工具输入/输出和本地日志 |
| **enrollment** | 把用户的**公钥**登记到其 Linux 账户的 `authorized_keys`（或 CA 证书） |
| **capability** | 短时、单次、动作绑定的授权；不是账户密码 |
| **break-glass** | 控制台/物理破窗，不经过网络和 MCP |
| **service identity** | `labexec` 等非人类服务账户，专用 key + forced command |

信任边界：

```
用户本机（较不可信）                     工作站（较可信）
┌──────────────────────┐                ┌──────────────────────────────┐
│ Agent → lab-mcp       │  用户 SSH key  │ sshd (2222)                   │
│   ├ OS ssh-agent      │ ─────────────► │  ├ 成员账户（无 sudo）        │
│   ├ ~/.ssh/lab_ed25519│                │  ├ a（管理员，独立 key）      │
│   └ 无管理员凭据      │                │  └ labexec（forced command）  │
│                       │                │ labd (root)                   │
│                       │                │  ├ lab_recover allowlist      │
│                       │                │  ├ lab_admin (admin uid)      │
│                       │                │  └ 审计/hash chain            │
│                       │                │ labadmin（隐藏，控制台/服务） │
└──────────────────────┘                └──────────────────────────────┘
```

**关键判断**：用户本机是较不可信的；任何放到 MCP 的长期管理员凭据，都等于把工作站
管理员权限复制到每台用户机器上。因此管理员凭据必须留在工作站。

---

## 2. 决策记录（ADR）

| 编号 | 决策 | 理由 |
|---|---|---|
| D1 | 私钥永不离开用户本机 | MCP/agent/配置/日志都可能泄露；私钥复制越多越危险 |
| D2 | MCP 不是密钥分发通道 | MCP 是本地 stdio，agent 能看到工具输出；不能当保险箱 |
| D3 | `labd` 是唯一特权边界 | 特权动作集中到 root 服务，按 uid + allowlist + 审计 |
| D4 | 兜底管理员账户本地化 | 隐藏账户只服务工作站 watchdog/控制台；无网络登录 |
| D5 | `publicuser` 不适用一人一钥 | 共享账户天然无法归属到个人；禁用 SSH 或专用运维 key |
| D6 | 默认管理员审核 enrollment | 4–10 人规模最简单、最可控；后续加一次性 code/CA |
| D7 | MCP 工具不返回任何秘密 | `lab_key.status` 只返回指纹；`lab_recover` 只返回结果 |
| D8 | per-user 本地 MCP | 不为多用户共享一个 MCP 进程；共享服务需要 OIDC+KMS，当前不做 |
| D9 | 公钥登记必须有 registry + audit | 便于跨用户重复检测、离职/丢设备吊销 |
| D10 | 锁死场景不走 MCP | 用户无法 SSH 时 MCP 也没有身份；必须控制台/watchdog |

---

## 3. 身份与账户模型

| 主体 | OS 账户 | key | sudo/管理员 | SSH | MCP |
|---|---|---|---|---|---|
| 成员（如 `<LAB_USER>`） | Linux 成员账户 | 自己的设备 key（可多把） | 目标：无 sudo | 2222，自己的账户 | 自己的本地 MCP |
| 管理员（人） | `a`（uid 1000） | 管理员自己的 admin key | 是 | 2222，`a` | 管理员自己的 MCP |
| 共享账户 `publicuser` | Linux | 不挂个人 key；专用运维 key 或禁用 SSH | 目标：移出 labusers | 建议禁用 | 不为其运行 MCP |
| `labexec` | Linux 系统账户 | labrunner 专用 key | 无 | forced command，仅转发 | 不使用 |
| `labadmin`/`LAB-Recovery` | Windows 本地管理员 | **无 key** | 是（仅本地） | **禁止** | **禁止** |

原则：

- MCP 必须用**当前 OS 用户自己的**身份和 key；`LAB_USER` 不能是别人的账户。
- 不允许多人共用同一个 Linux 账户做 SSH；共享账户只用于数据/历史兼容，不用于
  个人身份。
- `a` 的 admin key 只装在管理员设备；不放进成员 MCP 包。
- `labexec` 的 key 只属于 Windows 执行器；不放进任何人的 `authorized_keys`。

---

## 4. 密钥生命周期

### 4.1 生成

- 每人每设备一把：
  ```bash
  ssh-keygen -t ed25519 -a 100 -C "<LAB_USER>@laptop" -f ~/.ssh/lab_ed25519
  ```
- 建议设置 passphrase，并用 ssh-agent 解锁；MCP 不负责输入 passphrase。
- Windows：
  - 启用 OpenSSH Authentication Agent 服务；
  - `ssh-add $env:USERPROFILE\.ssh\lab_ed25519`；
  - 文件 ACL：`icacls key /inheritance:r /grant:r "$env:USERNAME:F" "SYSTEM:F"`。
- 禁止：
  - 把一把私钥复制给多个人；
  - 把私钥放进仓库、聊天、MCP 配置或工具输出；
  - 使用无 ACL 保护的 key 文件。

### 4.2 存储

| 场景 | 私钥位置 | MCP 如何用 |
|---|---|---|
| 有 ssh-agent（推荐） | OS keystore/agent | `ssh -o IdentityAgent=...`，MCP 不读 key |
| 无 agent | `~/.ssh/lab_ed25519`（600/ACL） | `ssh -i path`；MCP 只传路径 |
| 硬件 key | FIDO2 `sk-ssh-ed25519` | `ssh` 直接使用；私钥不出硬件 |

MCP 配置只允许：

```json
{
  "env": {
    "LAB_USER": "<LAB_USER>",
    "LAB_HOST": "192.0.2.10",
    "LAB_PORT": "2222",
    "LAB_KEY": "C:\\Users\\<LAB_USER>\\.ssh\\lab_ed25519",
    "LAB_SSH_AGENT": "\\\\.\\pipe\\openssh-ssh-agent"
  }
}
```

**禁止**：`LAB_TOKEN`、私钥内容、管理员密码、enrollment code 长期写入配置。

### 4.3 公钥登记（enrollment）

#### A1：管理员审核（当前推荐）

```bash
# 用户：只把 .pub 交给管理员
ssh-keygen -lf ~/.ssh/lab_ed25519.pub

# 管理员：核对指纹（面对面/语音念前 8 位）
ssh-keygen -lf user.pub
sudo /opt/lab/bin/lab-keyctl add <LAB_USER> ./user.pub --label laptop

# 用户测试
ssh -p 2222 -i ~/.ssh/lab_ed25519 <LAB_USER>@192.0.2.10 'id; hostname'
```

- 公钥不是秘密；安全点是管理员确认“这把 key 属于这个人”。
- MCP 的 `lab_key.enroll` 在 A1 模式下只生成本机 key、输出公钥和管理员命令；
  不接触私钥，不自行安装。

#### A2：一次性 enrollment code（P2，自助）

```text
管理员: labctl enroll-code --user <LAB_USER> --ttl 10m --label laptop
        -> ABCD-1234（当面/私聊，不进公开群）

用户:   lab_key.enroll --code ABCD-1234
        -> 本机生成 key；只把 {code,user,pubkey,label} POST 到 enrollment 端点

labd:   校验 code（哈希、单次、10 分钟、绑定 user/label、限流、来源 IP）
        -> 调 lab-keyctl add；标记 code 已用；审计

MCP:    ssh 测试；成功后才把该 key 设为默认
```

要求：

- 端点必须 HTTPS + 证书固定（或实验室内网 CA）；只对实验室网段开放。
- code 128 位随机，只存哈希，单次使用，10 分钟过期；不进日志/工具输出。
- 端点限流（如每用户 3 次/小时），失败计数，审计。
- code 不是私钥；它只授权“登记一把公钥”。

#### A3：SSH CA + 短时证书（P3，规模化）

- 工作站运行 `step-ca`/SSH CA；`sshd` 配 `TrustedUserCAKeys`。
- 用户通过 OIDC/设备码认证，获得 8 小时用户证书（principal = 用户名）。
- MCP 用 `CertificateFile`；私钥仍在本机/agent。
- 不再维护每用户 `authorized_keys`；离职/丢设备靠短 TTL + KRL 吊销。
- 适合用户 >20 或多工作站；4–10 人用 A1/A2 足够。

### 4.4 `authorized_keys` 格式

```text
# lab-keyctl user=<LAB_USER> label=laptop fp=SHA256:xxxx added=2026-11-27
no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAAC3... <LAB_USER>@laptop
```

- **不要用 `restrict`**：会禁用 pty/端口转发，成员无法正常交互。
- 不要用 `command=`；成员需要 shell。
- `from=` 可选；地址会变就不要加（OpenSSH 只支持通配，不支持 CIDR）。
- 权限：`~/.ssh` 700、`authorized_keys` 600，属主本人；`StrictModes yes`。

### 4.5 轮换

1. 用户生成新 key（新 label）。
2. `lab-keyctl add` 新公钥。
3. 测试新 key 能登录、能跑 `labctl status`。
4. `lab-keyctl remove <user> <old-fingerprint>`。
5. 旧私钥保留一段时间再删。

### 4.6 吊销

| 场景 | 操作 |
|---|---|
| 丢一台设备 | `lab-keyctl remove <user> <label/fp>` |
| 成员离职 | 删除该用户全部 key；`usermod -L`/删除账户 |
| 怀疑泄露 | 吊销指纹；检查审计；强制轮换 |
| CA 模式 | 短 TTL 自然过期；紧急用 KRL |

### 4.7 registry 与审计

- `/var/lib/lab/keys/registry.tsv`：`user, label, fingerprint, added, status`。
- `/var/log/lab/key-audit.log`（root 0700）：add/remove 的 uid、时间、指纹、来源。
- `lab-keyctl audit`：
  - 跨用户重复指纹；
  - 旧共享指纹 `SHA256:<OLD_KEY_FP>...`；
  - 权限/属主错误；
  - `labexec` 是否只有预期 key/options。

---

## 5. MCP 接口协定

### 5.1 `lab_key`

| action | 输入 | 输出 | 约束 |
|---|---|---|---|
| `status` | 无 | `{user, fingerprints[], agent, enrolled}` | **绝不返回私钥** |
| `enroll` | `{code?, label}` | `{public_key, fingerprint, status}` | 只上传公钥；code 不落盘 |
| `rotate` | `{label}` | `{new_fp, old_fp, status}` | 先加新、测试、再删旧 |
| `revoke` | `{fingerprint}` | `{removed}` | 只能删自己的；他人需 admin |

示例：

```json
// lab_key.status
{"user":"<LAB_USER>","fingerprints":["SHA256:abc..."],"agent":true,"enrolled":true}

// lab_key.enroll (A1)
{"public_key":"ssh-ed25519 AAAA... <LAB_USER>@laptop",
 "fingerprint":"SHA256:abc...",
 "next":"给管理员执行 lab-keyctl add <LAB_USER> ./laptop.pub --label laptop"}
```

### 5.2 `lab_recover`

- 固定动作：`fix_perms`、`restore_trash`、`remount`、`purge_my_scratch`、`reset_token`。
- MCP 只传动作和参数；**不传管理员密码**。
- `labd` 按 uid/归属校验，以 root 执行，写审计。
- 破坏性动作要求用户确认；跨用户/系统级动作需管理员审批。

### 5.3 `lab_admin`

- 仅 `admin` uid；不在普通成员工具列表。
- 不内置密码；管理员用自己的 key/MCP。
- 高风险动作要求二次确认 + 审计。

### 5.4 配置与日志

- 配置只放路径/agent/用户名；不放 token/私钥/管理员密码。
- 日志 redact：enrollment code、私钥内容、密码、`ssh -v` 的 key 材料。
- 工具输出只给指纹/状态/结果，不给秘密。

---

## 6. 兜底管理员协定

### 6.1 账户定位

- Windows：`labadmin`（或 `LAB-Recovery`）本地管理员，隐藏，随机密码，
  DPAPI/TPM 封存；**无 SSH key、无网络/RDP/交互登录，仅服务/控制台**。
- Linux：`root` 已存在；不额外建可登录管理员账户；控制台/`wsl -u root` 使用。
- 不放入 MCP、仓库、安装包、用户机器。

### 6.2 生成与封存

```powershell
# 工作站安装时，管理员执行
$pw = 64 位随机
New-LocalUser labadmin -Password $pw ...
Protect-Secret $pw C:\ProgramData\lab\secrets\labadmin.dpapi   # DPAPI LocalMachine
# ACL: Administrators + SYSTEM
# 隐藏登录界面；拒绝网络/RDP/交互登录；仅“作为服务登录”
```

当前状态：`labadmin` 已随机密码/DPAPI/隐藏/`需要密码 Yes`；**尚未拒绝网络/RDP**
（P2 补 secedit 登录权）。

### 6.3 使用方式

- **Watchdog 自动兜底**：固定剧本（重启 labd/executor、重挂、清 stale spool、
  冻结异常用户），不提供交互 shell；每次审计。
- **控制台破窗**：物理控制台 + 管理员解封；用完轮换。
- **MCP**：不参与；MCP 没有该凭据。

### 6.4 如果 MCP 需要“本机管理员动作”

不要给 MCP 密码；加特权 broker：

| 方案 | MCP 拿到 | 凭据在哪 | 结论 |
|---|---|---|---|
| A. labd capability | 无 | labd root | **推荐**：labd 本身就是 broker |
| B. 本地 broker 服务 | IPC 调用能力 | 服务内 DPAPI/TPM | 适合 MCP 与服务同机 |
| C. 短时 capability token | 签名 token | labd 签名私钥 | 适合自服务/审批 |
| D. per-machine sealed secret | 本机密文 | 本机 DPAPI/TPM | 多工作站折中 |
| E. MCP 内置共享密码 | 密码 | 每台 MCP | **不可接受** |

- B：Windows 服务以隐藏管理员运行，命名管道 ACL 只允许当前用户 + Administrators；
  只接受 `{action,args,nonce}` 白名单；不拼 shell；审计 + 限流。
- C：`{sub, act[], jti, exp, aud}`，Ed25519 签名，5 分钟、单次、绑定 uid；
  MCP 内存保存，不落盘。
- D：安装时生成 per-machine secret，封存本机；不复制到 MCP 包。
- E：等于把管理员密码发给每个用户；拒绝。

### 6.5 锁死场景

- 用户 SSH 都进不来：MCP 也没有身份；`lab_recover` 不可用。
- 走控制台破窗或 watchdog；不要把管理员凭据预置到 MCP 来“预防”这种情况。
- 破窗后：修复权限/挂载/账户，轮换密码，审计。

### 6.6 为什么 MCP 不内置/分发管理员账户

- **MCP 包/配置会被复制**：任何内置密码/key 都随包分发；用户能读、agent 能看、
  日志可能记录。混淆或加密内置在客户端都不构成安全边界。
- **共享密码等于后门**：拿到 MCP 的任何人都能拿到工作站管理员权限；这与
  “不向用户暴露”直接矛盾。
- **正确替代**：
  - 日常特权动作 → `labd` capability（用户 SSH 身份 + 固定 allowlist）；
  - MCP 本机管理员动作 → 本地 broker 服务（凭据只在服务内解封）；
  - 跨机器兜底 → per-machine DPAPI/TPM sealed secret 或短时 capability token；
  - 人类管理员 → 自己的 admin key，不用共享账户。
- **唯一例外**：`LAB-Recovery` 是工作站本地控制台/服务账户，不属于 MCP，也不分发。
  如果连它都需要“远程分发”，说明设计已经退化成共享后门，应拒绝。

---

## 7. 威胁模型

| 威胁 | 影响 | 缓解 | 残余风险 |
|---|---|---|---|
| MCP 配置/日志泄露 | 私钥/凭据泄露 | 不放秘密；agent；ACL；redact | 本机被攻破 |
| Agent 读取工具输出 | 秘密泄露 | 工具只返回指纹/结果 | Agent 可读本地文件（本机沙箱另做） |
| MCP 包泄露 | 内置凭据泄露 | **包内无秘密**；首次安装生成 | 供应链攻击（需签名/校验） |
| 多人共用 key | 无法归因/吊销 | registry + audit 拒绝重复 | 管理员手动绕过 |
| 共享管理员密码进 MCP | 每台机器都是管理员 | 拒绝；capability/broker | 无 |
| enrollment MITM | 攻击者登记自己的 key | TLS 固定 + 一次性 code | 内网被攻破 |
| code 重放 | 未授权登记 | 单次、TTL、哈希、限流 | 内部人抢先用 |
| 设备丢失 | 未授权访问 | 按 label/fp 吊销 | 吊销前窗口 |
| `publicuser` 共享 key | 共享 root/身份 | 禁用 SSH 或专用运维 key + 移出 sudo | 共享账户本身 |
| MCP 被攻破 | 以该成员身份操作 | 成员无 sudo；labd 策略/审计 | 成员级破坏 |
| 管理员账户进 MCP | 工作站管理员泄露 | 严禁；labd capability | 无（设计上） |

---

## 8. 多实例/多工作站分发

### 8.1 推荐：per-user 本地 MCP

- 每个用户在自己的机器上运行 `lab-mcp`，以自己 OS 用户身份；
- 使用自己的 key/agent；
- 没有共享 MCP 服务，没有共享 key；
- 管理员用管理员自己的 MCP。

### 8.2 集中式 MCP（不推荐，除非有平台团队）

- 一个 MCP 服务对多用户：必须 OIDC 识别用户 + Vault/KMS 存每用户 key；
- MCP 服务成为高价值目标；需要强隔离、审计、限流；
- 不能用一个共享 SSH key 代表所有用户。

### 8.3 多工作站兜底

- 每台工作站自己的隐藏管理员账户，per-machine DPAPI/TPM；
- 不复制到其他机器/MCP；
- 需要集中管理时用 Ansible/Intune/GPO/Secrets Manager，不是 MCP 包。

---

## 9. 落地计划

### P1（当前）

1. 新增 `/opt/lab/bin/lab-keyctl`（root）：
   - `add/list/remove/audit`；
   - 校验 key 类型/指纹；拒绝旧共享指纹；跨用户重复检测；
   - 备份、registry、audit log。
2. `lab-users.sh` 删除“复制 `/home/<ADMIN_USER>/.ssh/authorized_keys`”逻辑；新用户空 key。
3. `lab-mcp` 增加 `lab_key.status`（只读指纹/agent 状态）。
4. `labd` 实现 `lab_recover` 固定 allowlist；审计。
5. `labadmin` 补拒绝网络/RDP/交互登录（secedit）。
6. 恢复 SSH 后执行 A1 迁移：管理员 key → 成员 key → 删除共享 key → audit。

### P2

1. 一次性 code + HTTPS enrollment 端点（A2）。
2. `lab_key.enroll/rotate/revoke` 完整实现；审批/限流。
3. `lab_admin` 工具（admin uid）。
4. `publicuser` 决策：禁用 SSH 或专用运维 key + 移出 sudo。
5. Windows 22 端口 key 清理（只留 admin key）。

### P3

1. SSH CA（step-ca）+ OIDC 短时证书（A3）。
2. KRL/吊销自动化。
3. 多工作站 secrets manager 集成。

---

## 10. 验收测试

1. **新成员 onboarding**：无共享 key，管理员 add 公钥后能登录；MCP `lab_key.status`
   显示指纹。
2. **旧 key 失效**：删除共享指纹后，旧私钥登录失败；新 key 成功。
3. **跨用户重复**：把 A 的公钥 add 到 B，`lab-keyctl` 拒绝并告警。
4. **工具无秘密**：`lab_key.status`/`enroll`/`lab_recover` 输出不含私钥/密码/code。
5. **code 一次性**：同一 code 第二次 enroll 失败；过期失败。
6. **轮换**：新 key 可用后删旧；旧 key 立即失败。
7. **兜底**：`labadmin` 控制台可登录，网络/RDP 被拒；MCP 无法调用其凭据。
8. **审计**：registry/audit log 有记录；hash chain 可校验。
9. **publicuser**：SSH 禁用或专用 key；不共享个人 key。
10. **锁死**：用户无法 SSH 时，MCP 不提供绕过；控制台/watchdog 恢复。

---

## 11. 运维手册（摘要）

### 新成员
1. 建 Linux 账户（无 sudo）。
2. 用户生成 key，交 `.pub`。
3. 管理员核对指纹，`lab-keyctl add`。
4. 用户测试 SSH；MCP 配置 `LAB_USER` + key/agent。
5. `lab-keyctl audit`。

### 新设备
1. 同一用户生成新 key（新 label）。
2. `lab-keyctl add` 新公钥。
3. 测试；旧设备 key 保留或按需吊销。

### 丢设备
1. `lab-keyctl remove <user> <label/fp>`。
2. 检查审计；必要时轮换其他 key。

### 离职
1. `lab-keyctl remove` 全部 key。
2. `usermod -L`/删除账户；清理 sudoers。
3. 审计。

### 管理员破窗
1. 控制台登录 `labadmin`（密码从 DPAPI 解封）。
2. 修复权限/挂载/服务。
3. 轮换密码；审计。

---

## 12. 当前状态与未决

| 项 | 状态 |
|---|---|
| 共享 key 仍存在于 `a/<LEGACY_USER>/<LAB_USER>/publicuser` | **未迁移** |
| `lab-keyctl` | 未实现 |
| `lab_key` MCP 工具 | 未实现 |
| `labadmin` 网络/RDP 拒绝 | 未做（P2） |
| `publicuser` SSH/sudo | 未决定 |
| Windows 22 端口 key | 未清理 |
| 工作站 SSH | 当前 banner 前关闭，未做任何变更 |

**未决**：
1. `publicuser` 是禁用 SSH 还是保留专用运维 key？
2. Windows 22 端口是否只保留 admin key，还是停止 OpenSSH Server？
3. 是否在 P2 引入一次性 code，还是先长期用管理员审核？
4. 是否在 P3 引入 SSH CA（step-ca）？

---

## 13. 一句话总结

**MCP 不分发私钥，也不持有管理员凭据；它只用自己的 SSH 身份登记公钥、调用 labd 的
受限能力。管理员账户留在工作站，用 DPAPI/TPM 封存，靠 watchdog/控制台破窗。**

---

## 附录 A：Enrollment API（P2 草案）

### A.1 管理员发码

```text
labctl enroll-code --user <LAB_USER> --label laptop --ttl 600
-> {"enrollment_id":"enr_...","code":"ABCD-1234-EFGH-5678","expires_at":"..."}
```

- code 只显示一次；服务端只存 `sha256(code + pepper)`。
- 绑定 `user + label`；单次使用；10 分钟过期；每用户 3 次/小时限流。
- 通过当面/私聊交付，不进公开群、不进 MCP 日志。

### A.2 MCP 登记公钥

```http
POST /v1/enroll
Content-Type: application/json

{
  "code": "ABCD-1234-EFGH-5678",
  "user": "<LAB_USER>",
  "label": "laptop",
  "public_key": "ssh-ed25519 AAAAC3... <LAB_USER>@laptop",
  "fingerprint": "SHA256:abc..."
}
```

成功：

```json
{
  "ok": true,
  "user": "<LAB_USER>",
  "label": "laptop",
  "fingerprint": "SHA256:abc...",
  "key_type": "ssh-ed25519",
  "enrolled_at": "2026-11-27T12:00:00+08:00"
}
```

失败：

```json
{"ok": false, "code": "CODE_EXPIRED|CODE_USED|USER_MISMATCH|KEY_DUPLICATE|KEY_BLACKLISTED|RATE_LIMITED",
 "message": "..."}
```

安全要求：

- HTTPS + 证书固定（或实验室内网 CA）；只对实验室网段开放。
- 校验 code 哈希/单次/TTL/绑定 user+label/来源 IP；失败计数与告警。
- 服务端以 root 调 `lab-keyctl add`；不接受任意命令/路径。
- 成功后 code 立即失效；审计记录 `enrollment_id`、user、label、fingerprint、IP、时间。
- **不返回任何私钥/管理员凭据。**

### A.3 已登记后的状态/吊销

- `lab_key.status` → 通过用户 SSH 调 `labctl key status`（labd）：
  ```json
  {"user":"<LAB_USER>","fingerprints":["SHA256:abc..."],"agent":true,"enrolled":true}
  ```
- `lab_key.revoke` → 通过用户 SSH 调 `labctl key revoke --fingerprint ...`；
  只能删自己的 key；删他人需 admin。
- `lab_key.rotate` → 生成新 key → 调 `/v1/enroll`（或管理员 add）→ SSH 测试 →
  删旧 fingerprint。

## 附录 B：MCP 工具 schema 摘要

| 工具 | action | 关键字段 | 返回秘密？ |
|---|---|---|---|
| `lab_key` | `status` | 无 | 否（仅指纹） |
| `lab_key` | `enroll` | `code?`, `label` | 否（仅公钥/状态） |
| `lab_key` | `rotate` | `label` | 否 |
| `lab_key` | `revoke` | `fingerprint` | 否 |
| `lab_recover` | `fix_perms`/`restore_trash`/`remount`/`purge_my_scratch`/`reset_token` | 目标路径/ID | 否 |
| `lab_admin` | 管理动作 | 仅 admin uid | 否 |

错误码建议：`UNAUTHORIZED`、`APPROVAL_REQUIRED`、`RATE_LIMITED`、`KEY_DUPLICATE`、
`KEY_BLACKLISTED`、`CODE_EXPIRED`、`CODE_USED`、`NOT_ENROLLED`、`POLICY_DENIED`。

## 附录 C：文档维护

- 本协定变更需记录版本、日期、决策编号（D1–D10）和影响范围。
- 与 `docs/P1-STATUS.md`、`README.md`、`LAB-ORCHESTRATION-PLAN.md` 的链接保持同步。
- 任何实现偏离本协定（例如 MCP 内置凭据）必须在评审中明确拒绝或走新的 ADR。

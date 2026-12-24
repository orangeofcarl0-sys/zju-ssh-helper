# MCP 身份、密钥与兜底管理员协定

> **状态**：P1 已定稿，作为后续实现的依据；**不是**当前能力清单。
> **日期**：2026-11-27；2026-11-30 按实现核对。
> **权威性**：本文件是**身份/密钥/破窗策略**的唯一事实源。管理员操作步骤见
> [`MCP-ADMIN-RUNBOOK.md`](MCP-ADMIN-RUNBOOK.md)；工具与字段见
> [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)。
>
> **实现状态（2026-11-30）**
>
> - 已实现：私钥不经过 MCP（配置只放 `LAB_KEY` 路径）；SSH key 认证；
>   `labd` 用 `SO_PEERCRED` 认 uid；成员只能看自己的作业。
> - 与本文目标不一致：MCP 有 9 个工具（`lab_workstation` / `lab_plan` / `lab_job` /
>   `lab_exec` / `lab_usage` / `lab_put` / `lab_get` / `lab_ssh` / `lab_shell`），
>   **没有** `lab_key` / `lab_recover` / `lab_admin`；`labd` 的 `recover.action`
>   是返回 `"P2 实现"` 的占位。
> - 未实现（原 P2/P3 设计草案，均未排期）：公钥自助登记、一次性 code、SSH CA 短时证书、
>   `lab-keyctl`、`labadmin` 破窗自动化。当前仍由管理员手工开户/发钥/回收。
>
> 阅读时把 §5、§9 中标注「目标」的条目不当作现有能力。

---

## 0. 一页结论

1. **私钥永不经过 MCP。** 私钥只在成员本机生成和保管；MCP 调用 `ssh`，由密钥文件
   完成认证。MCP 配置只放**路径**，不放内容。
2. **MCP 不做密钥分发。** 公钥不是秘密；安全点是「谁有权给哪个账户加 key」。
   当前由管理员人工审核；一次性 code / SSH CA 是后续目标。
3. **管理员凭据不进 MCP。** `labd`（root）是唯一特权边界；MCP 用成员自己的 SSH
   身份调用受限能力，labd 按 uid + allowlist 执行并审计。
4. **兜底管理员只留在工作站。** 隐藏账户用随机密码 + DPAPI/TPM 封存，仅供
   watchdog / 控制台破窗；不进 MCP 包、配置、仓库或成员机器。
5. **多实例用「能力」而不是「共享密码」。** 推荐 per-user 本地 MCP；跨机器兜底用
   短时 capability token、per-machine sealed secret 或 SSH CA。
6. **一人一身份，一设备一钥。** 同一人可以有多把设备 key；不同人绝不共用私钥；
   共享账户不适用一人一钥。
7. **MCP 救不了「已经无法登录」的场景。** 锁死/权限全坏时走控制台破窗或 watchdog。

---

## 1. 术语与信任边界

| 术语 | 含义 |
|---|---|
| **MCP** | 成员本机的 stdio server（`lab-mcp`）；以当前 OS 用户运行，不是共享服务 |
| **labd** | 工作站 WSL 的 root 控制面；Unix socket、SQLite、调度、策略、审计 |
| **agent** | 调用 MCP 工具的 LLM/客户端；能看到工具输入/输出和本地日志 |
| **enrollment** | 把成员**公钥**登记到其 Linux 账户的 `authorized_keys`（或 CA 证书） |
| **capability** | 短时、单次、动作绑定的授权；不是账户密码 |
| **break-glass** | 控制台/物理破窗，不经过网络和 MCP |
| **service identity** | `labexec` / `labrunner` 等非人类服务账户，专用 key + 强制命令 |

信任边界：

```text
成员本机（较不可信）                    工作站（较可信）
┌──────────────────────┐                ┌──────────────────────────────┐
│ Agent → lab-mcp       │  成员 SSH key  │ sshd (2222)                   │
│   ├ ~/.ssh/lab_ed25519│ ─────────────► │  ├ 成员账户（无 sudo）        │
│   └ 无管理员凭据      │                │  ├ 管理员账户（独立 key）     │
│                       │                │  └ labexec（forced command）  │
│                       │                │ labd (root)                   │
│                       │                │  ├ 队列/策略/审计             │
│                       │                │  └ 受控能力（目标）           │
│                       │                │ labadmin（隐藏，控制台/服务） │
└──────────────────────┘                └──────────────────────────────┘
```

**关键判断**：成员本机是较不可信的；任何放到 MCP 的长期管理员凭据，都等于把工作站
管理员权限复制到每台成员机器上。因此管理员凭据必须留在工作站。

---

## 2. 决策记录（ADR）

| 编号 | 决策 | 理由 |
|---|---|---|
| D1 | 私钥永不离开成员本机 | MCP/agent/配置/日志都可能泄露；私钥复制越多越危险 |
| D2 | MCP 不是密钥分发通道 | MCP 是本地 stdio，agent 能看到工具输出；不能当保险箱 |
| D3 | `labd` 是唯一特权边界 | 特权动作集中到 root 服务，按 uid + allowlist + 审计 |
| D4 | 兜底管理员账户本地化 | 隐藏账户只服务工作站 watchdog/控制台；无网络登录 |
| D5 | 共享账户不适用一人一钥 | 共享账户天然无法归属到个人；不用于个人任务 |
| D6 | 默认管理员审核 enrollment | 4–10 人规模最简单、最可控；后续加一次性 code/CA |
| D7 | MCP 工具不返回任何秘密 | 只返回状态/指纹/结果 |
| D8 | per-user 本地 MCP | 不为多用户共享一个 MCP 进程；共享服务需要 OIDC+KMS，当前不做 |
| D9 | 公钥登记必须有记录 + 审计 | 便于跨用户重复检测、离职/丢设备吊销 |
| D10 | 锁死场景不走 MCP | 用户无法 SSH 时 MCP 也没有身份；必须控制台/watchdog |

---

## 3. 身份与账户模型

| 主体 | OS 账户 | key | sudo/管理员 | SSH | MCP |
|---|---|---|---|---|---|
| 成员 | Linux 成员账户 `<LAB_USER>` | 自己的设备 key（可多把） | 目标：无 sudo | 2222，自己的账户 | 自己的本地 MCP |
| 管理员（人） | `<ADMIN_USER>` | 管理员自己的 admin key | 是 | 2222 | 管理员自己的 MCP |
| 共享账户 | Linux | 不挂个人 key；专用运维 key 或禁用 SSH | 目标：无 | 建议禁用/仅运维 | 不为其运行 MCP |
| `labexec` | Linux 系统账户 | `labrunner` 专用 key | 无 | forced command，仅转发 | 不使用 |
| 兜底管理员 | Windows 本地管理员 | **无 key** | 是（仅本地） | **禁止** | **禁止** |

原则：

- MCP 必须用**当前 OS 用户自己的**身份和 key；`LAB_USER` 不能是别人的账户。
- 不允许多人共用同一个 Linux 账户做 SSH；共享账户只用于数据/历史兼容。
- 管理员 key 只装在管理员设备；不放进成员 MCP 包。
- `labexec` 的 key 只属于 Windows 执行器；不放进任何人的 `authorized_keys`。

---

## 4. 密钥生命周期

### 4.1 生成

每人每设备一把：

```bash
ssh-keygen -t ed25519 -a 100 -C "<user>@<device>" -f ~/.ssh/lab_ed25519
```

**MCP 专用 key 必须无口令。** 原因：`lab_mcp.py` 固定使用

```text
ssh -T -p <port> -i <key> -o BatchMode=yes -o IdentitiesOnly=yes
```

- `BatchMode=yes` 禁止口令/交互提示；
- `IdentitiesOnly=yes` 只提供指定 key；
- MCP **不读 ssh-agent**，所以「用 agent 解锁带口令的 key」在 MCP 里不成立。

如果你希望交互登录用带口令的 key，**另建一把**给终端/ssh-agent 用，
不要把它设为 `LAB_KEY`。不要为了省事给 MCP key 加口令。

Windows 权限（只在报 `Bad permissions` 时）：

```powershell
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /inheritance:r
icacls "$env:USERPROFILE\.ssh\lab_ed25519" /grant:r "$env:USERNAME:F"
```

禁止：

- 把一把私钥复制给多个人；
- 把私钥放进仓库、聊天、MCP 配置或工具输出；
- 使用无 ACL 保护的 key 文件。

### 4.2 存储

| 场景 | 私钥位置 | MCP 如何用 |
|---|---|---|
| 推荐 | `~/.ssh/lab_ed25519`（600/ACL） | `ssh -i <path>`；MCP 只传路径 |
| 交互登录（可选） | 另一把带口令的 key + ssh-agent | 不用于 MCP |
| 硬件 key | FIDO2 `sk-ssh-ed25519` | `ssh` 直接使用；私钥不出硬件 |

MCP 配置只允许：

```json
{
  "env": {
    "LAB_HOST": "<LAB_HOST>",
    "LAB_PORT": "2222",
    "LAB_USER": "<LAB_USER>",
    "LAB_KEY": "C:\\Users\\<user>\\.ssh\\lab_ed25519",
    "LAB_REMOTE_CLIENT": "/opt/lab/bin/labd-client",
    "LAB_WORKSPACE": "<DATA_ROOT_WIN>\\<LAB_USER>"
  }
}
```

`LAB_WORKSPACE` 只是远端工作区路径，不是身份凭据。

**禁止**：`LAB_TOKEN`、私钥内容、管理员密码、enrollment code 长期写入配置。
`LAB_SSH_AGENT` **未实现**，不要写进配置期待它生效。

### 4.3 公钥登记（enrollment）

#### 当前（A1：管理员审核）

1. 成员生成 key，打印指纹：

   ```bash
   ssh-keygen -lf ~/.ssh/lab_ed25519.pub
   ```

2. 成员把 `.pub` 交给管理员，并通过**另一个渠道**核对 `SHA256:` 前 8 位；
3. 管理员按 [`MCP-ADMIN-RUNBOOK.md`](MCP-ADMIN-RUNBOOK.md) §2.4 写入
   `authorized_keys`；
4. 成员用 [`MCP-ADMIN-RUNBOOK.md`](MCP-ADMIN-RUNBOOK.md) §2.5 的命令测试。

公钥不是秘密；安全点是管理员确认「这把 key 属于这个人」。

#### 目标（P2：一次性 code）

```text
管理员: labctl enroll-code --user <user> --ttl 10m --label laptop
        -> ABCD-1234（当面/私聊，不进公开群）

成员:   lab_key.enroll --code ABCD-1234
        -> 本机生成 key；只把 {code,user,pubkey,label} POST 到 enrollment 端点

labd:   校验 code（哈希、单次、10 分钟、绑定 user/label、限流、来源 IP）
        -> 调 lab-keyctl add；标记 code 已用；审计
```

要求：HTTPS + 证书固定（或实验室内网 CA）；只对实验室网段开放；code 128 位随机、
只存哈希、单次使用、10 分钟过期；端点限流与审计。**当前未实现。**

#### 目标（P3：SSH CA）

工作站运行 `step-ca`/SSH CA；`sshd` 配 `TrustedUserCAKeys`。成员通过 OIDC/设备码
获得 8 小时证书（principal = 用户名）。MCP 用 `CertificateFile`；私钥仍在本机/agent。
适合用户 >20 或多工作站；4–10 人用 A1/A2 足够。**当前未实现。**

### 4.4 `authorized_keys` 格式

```text
# lab-keyctl user=<user> label=laptop fp=SHA256:xxxx added=2026-11-27
no-agent-forwarding,no-X11-forwarding ssh-ed25519 AAAA... <user>@<device>
```

- **不要用 `restrict`**：会禁用 pty/端口转发，成员无法正常交互。
- 不要用 `command=`；成员需要 shell。
- `from=` 可选；地址会变就不要加（OpenSSH 只支持通配，不支持 CIDR）。
- 权限：`~/.ssh` 700、`authorized_keys` 600，属主本人；`StrictModes yes`。

### 4.5 轮换

1. 成员生成新 key（新 label）；
2. 管理员追加新公钥；
3. 测试新 key 能登录、能跑 `labd-client --call hello '{}'`；
4. 删除旧指纹对应行；
5. 旧私钥保留一段时间再删；记录轮换日期与原因。

### 4.6 吊销

| 场景 | 操作 |
|---|---|
| 丢一台设备 | 按指纹/label 删除 `authorized_keys` 条目 |
| 成员离职 | 删除全部 key；`usermod -L`/删除账户；清理 sudoers |
| 怀疑泄露 | 吊销指纹；检查审计；强制轮换 |
| CA 模式（目标） | 短 TTL 自然过期；紧急用 KRL |

### 4.7 记录与审计

- 当前：在私有 `group/ops` 记录 `成员 | 用户 | 设备 | 指纹 | 日期 | 管理员`；
- 目标：`/var/lib/lab/keys/registry.tsv` + `lab-keyctl audit`（跨用户重复指纹、
  权限/属主错误、`labexec` 是否只有预期 key）；
- 审计日志含 uid、时间、指纹、来源；**不含私钥内容**。

---

## 5. MCP 接口协定

### 5.1 当前（P1，已实现）

| 工具 | 作用 | 是否返回秘密 |
|---|---|---|
| `lab_workstation` | 队列/执行器/磁盘 | 否 |
| `lab_plan` | 本机 vs 远端建议 | 否 |
| `lab_job` | submit/list/get/logs/cancel | 否 |
| `lab_usage` | 用量/磁盘 | 否 |

### 5.2 目标（未实现，不要向成员承诺）

| 工具 | action | 约束 |
|---|---|---|
| `lab_key` | `status` / `enroll` / `rotate` / `revoke` | 只处理公钥/指纹，绝不返回私钥 |
| `lab_recover` | `fix_perms` / `restore_trash` / `remount` / `purge_my_scratch` / `reset_token` | 固定 allowlist；按 uid 校验；破坏性动作要确认 |
| `lab_admin` | 管理动作 | 仅 admin uid；不在普通成员工具列表 |

### 5.3 配置与日志

- 配置只放路径/用户名；不放 token/私钥/管理员密码。
- 日志 redact：enrollment code、私钥内容、密码、`ssh -v` 的 key 材料。
- 工具输出只给指纹/状态/结果，不给秘密。

---

## 6. 兜底管理员协定

### 6.1 账户定位

- Windows：隐藏的本地管理员账户，随机密码，DPAPI/TPM 封存；
  **无 SSH key、无网络/RDP/交互登录，仅服务/控制台**。
- Linux：`root` 已存在；不额外建可登录管理员账户；控制台/`wsl -u root` 使用。
- 不放入 MCP、仓库、安装包、成员机器。

### 6.2 生成与封存

```powershell
# 工作站安装时，管理员执行
$pw = 64 位随机
New-LocalUser <RECOVERY_USER> -Password $pw ...
Protect-Secret $pw <LAB_HOME_WIN>\secrets\<RECOVERY_USER>.dpapi   # DPAPI LocalMachine
# ACL: Administrators + SYSTEM
# 隐藏登录界面；拒绝网络/RDP/交互登录；仅“作为服务登录”
```

具体账户名、封存路径、登录权配置只在私有 `group/ops` 记录；本文不写。

### 6.3 使用方式

- **Watchdog 自动兜底**：固定剧本（重启 labd/executor、重挂、清 stale spool、
  冻结异常用户），不提供交互 shell；每次审计。
- **控制台破窗**：物理控制台 + 管理员解封；用完轮换。
- **MCP**：不参与；MCP 没有该凭据。

### 6.4 如果 MCP 需要「本机管理员动作」

不要给 MCP 密码；加特权 broker：

| 方案 | MCP 拿到 | 凭据在哪 | 结论 |
|---|---|---|---|
| A. labd capability | 无 | labd root | **推荐**：labd 本身就是 broker |
| B. 本地 broker 服务 | IPC 调用能力 | 服务内 DPAPI/TPM | 适合 MCP 与服务同机 |
| C. 短时 capability token | 签名 token | labd 签名私钥 | 适合自服务/审批 |
| D. per-machine sealed secret | 本机密文 | 本机 DPAPI/TPM | 多工作站折中 |
| E. MCP 内置共享密码 | 密码 | 每台 MCP | **不可接受** |

### 6.5 锁死场景

- 成员 SSH 都进不来：MCP 也没有身份；`lab_recover` 不可用。
- 走控制台破窗或 watchdog；不要把管理员凭据预置到 MCP 来「预防」这种情况。
- 破窗后：修复权限/挂载/账户，轮换密码，审计。

### 6.6 为什么 MCP 不内置/分发管理员账户

- **MCP 包/配置会被复制**：任何内置密码/key 都随包分发；成员能读、agent 能看、
  日志可能记录。混淆或加密内置在客户端都不构成安全边界。
- **共享密码等于后门**：拿到 MCP 的任何人都能拿到工作站管理员权限。
- **正确替代**：日常特权动作 → labd capability；本机管理员动作 → 本地 broker；
  跨机器兜底 → per-machine sealed secret；人类管理员 → 自己的 admin key。
- **唯一例外**：工作站本地的恢复账户，不属于 MCP，也不分发。

---

## 7. 威胁模型

| 威胁 | 影响 | 缓解 | 残余风险 |
|---|---|---|---|
| MCP 配置/日志泄露 | 私钥/凭据泄露 | 不放秘密；ACL；redact | 本机被攻破 |
| Agent 读取工具输出 | 秘密泄露 | 工具只返回状态/结果 | Agent 可读本地文件 |
| MCP 包泄露 | 内置凭据泄露 | **包内无秘密**；首次安装生成 | 供应链攻击（需校验） |
| 多人共用 key | 无法归因/吊销 | 记录 + 审计拒绝重复 | 管理员手动绕过 |
| 共享管理员密码进 MCP | 每台机器都是管理员 | 拒绝；capability/broker | 无 |
| enrollment MITM（目标） | 攻击者登记自己的 key | TLS 固定 + 一次性 code | 内网被攻破 |
| code 重放（目标） | 未授权登记 | 单次、TTL、哈希、限流 | 内部人抢先用 |
| 设备丢失 | 未授权访问 | 按 label/fp 吊销 | 吊销前窗口 |
| MCP 被攻破 | 以该成员身份操作 | 成员无 sudo；策略/审计 | 成员级破坏 |
| 管理员账户进 MCP | 工作站管理员泄露 | 严禁 | 无（设计上） |

---

## 8. 多实例 / 多工作站

### 8.1 推荐：per-user 本地 MCP

- 每个成员在自己的机器上运行 `lab-mcp`，以自己 OS 用户身份；
- 使用自己的 key；
- 没有共享 MCP 服务，没有共享 key；
- 管理员用管理员自己的 MCP。

### 8.2 集中式 MCP（不推荐）

一个 MCP 服务对多用户：必须 OIDC 识别用户 + Vault/KMS 存每用户 key；
服务成为高价值目标；需要强隔离、审计、限流。不能用一个共享 SSH key 代表所有用户。

### 8.3 多工作站兜底

每台工作站自己的隐藏管理员账户，per-machine DPAPI/TPM；不复制到其他机器/MCP。
需要集中管理时用 Ansible/Intune/GPO/Secrets Manager，不是 MCP 包。

---

## 9. 落地计划

### P1（当前）

1. 管理员人工 enrollment（见 [`MCP-ADMIN-RUNBOOK.md`](MCP-ADMIN-RUNBOOK.md)）。
2. 成员账户默认无 sudo；sudoers 收窄作为独立变更评审。
3. `labd` 审计、`labctl audit verify`、作业隔离与资源限制。
4. 兜底管理员随机密码/DPAPI/隐藏；网络/RDP 拒绝按现场方案推进。

### P2

1. `lab-keyctl`（add/list/remove/audit）+ registry + audit log。
2. `lab_key.status`（只读指纹/状态）。
3. 一次性 code + HTTPS enrollment 端点。
4. `lab_recover` 固定 allowlist；破坏性动作确认。
5. `lab_admin`（仅 admin uid）。
6. 共享账户决策：禁用 SSH 或专用运维 key。

### P3

1. SSH CA（step-ca）+ OIDC 短时证书。
2. KRL/吊销自动化。
3. 多工作站 secrets manager 集成。

---

## 10. 验收测试

**当前可执行：**

1. 新成员 onboarding：只发 `.pub`，管理员登记后能登录；MCP 用 `LAB_USER` + `LAB_KEY` 路径。
2. 旧 key 失效：删除指纹后旧私钥登录失败；新 key 成功。
3. 工具无秘密：工具集（含 `lab_exec`/`lab_put`/`lab_get`/`lab_ssh`/`lab_shell`）
   的输出不含私钥/密码；`lab_ssh`/`lab_shell` 默认开启，本人应知晓它们绕过
   labd 审计；不需要时用 `LAB_DISABLE_SSH=1` 关闭。
4. 一人一钥：不同成员不共用 key；`authorized_keys` 无重复 blob。
5. 锁死：成员无法 SSH 时，MCP 不提供绕过；控制台/watchdog 恢复。

**目标（P2/P3，当前不可执行）：**

6. `lab_key.status` 显示指纹；`enroll/rotate/revoke` 只处理公钥。
7. 一次性 code 第二次/过期失败。
8. `labadmin` 控制台可登录，网络/RDP 被拒；MCP 无法调用其凭据。
9. registry/audit log 有记录；hash chain 可校验。

---

## 11. 一句话总结

**MCP 不分发私钥，也不持有管理员凭据；它只用自己的 SSH 身份调用 labd 的受限能力。
管理员账户留在工作站，用 DPAPI/TPM 封存，靠 watchdog/控制台破窗。**

---

## 附录 A：Enrollment API（P2 设计草案，未实现）

```http
POST /v1/enroll
Content-Type: application/json

{
  "code": "ABCD-1234-EFGH-5678",
  "user": "<user>",
  "label": "laptop",
  "public_key": "ssh-ed25519 AAAA... <user>@<device>",
  "fingerprint": "SHA256:abc..."
}
```

成功返回 `{ok, user, label, fingerprint, key_type, enrolled_at}`；
失败返回 `CODE_EXPIRED|CODE_USED|USER_MISMATCH|KEY_DUPLICATE|KEY_BLACKLISTED|RATE_LIMITED`。

安全要求：HTTPS + 证书固定；只对实验室网段开放；code 只存哈希、单次、TTL、
绑定 user+label、限流；服务端以 root 调 `lab-keyctl add`，不接受任意命令/路径；
不返回任何私钥/管理员凭据。

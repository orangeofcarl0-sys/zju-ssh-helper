# Pi Durable 接管运维 — 详细分析与实施计划

> 状态：Stage D 已部署并通过站侧 E2E（2026-12-11，OpenCode Go）；P4 未开始。目标不是“给模型一个管理员 shell”，而是让 Pi Durable 成为
> **日常运维的统一编排入口**：它计划、调用受控工具、走 gate/票据/快照、报告结果；
> 传统 CLI/SSH/MCP 与可视化面板仍然保留，并可在 agent 故障时独立工作。

## 1. 目标与边界

### 1.1 目标

- 成员/管理员把运维请求交给 Pi Durable（inbox/聊天/面板），它负责：
  查询状态与日志 → 制定步骤 → 逐条过 gate → 调用受控执行工具 → 回报结果。
- 覆盖范围：作业提交、Windows-only 命令、workspace 内环境修复、软件安装/升级、
  服务重启、清理与巡检等**日常运维**。
- 传统入口不退化：`labctl`、`lab_exec`、`lab_shell`、`lab-mcp`、SSH 仍然可用，
  与 agent 共用同一队列/审计；agent 挂掉不影响它们。
- 可视化面板从“只读”升级为“运维控制台”：决策、作业、执行记录、快照、
  审批/取消/回滚；但所有写操作都要身份与审计。

### 1.2 明确不做（硬边界）

- 不给模型任意管理员 shell、不把管理员密码/DPAPI 交给 agent。
- T3（磁盘/引导/日志/Defender/服务创建/HKLM/凭据导出等）仍然**硬拒绝**，
  agent 无权覆盖。
- agent 不能改自己的 prompt、skill、gate 代码、策略或审计。
- 不做“静默自治”：T2 及以上必须有人类可见的工单/审批或快照回滚路径。
- 不以“接管”为名绕过 labd 的 typed job 策略；执行仍然落到 labd/受控执行器。

## 2. 现状与差距

| 能力 | 现状 | 接管所需 |
|---|---|---|
| 请求分类 | `lab/labops` gate（T0–T4、reviewer、哈希链审计） | 保持；增加“执行票据” |
| 宿主 | `lab/labops/host`（Pi Durable 1.8.0，只读工具 `labops_gate`） | 增加作业/执行/快照工具 |
| 执行器 | labd（python/matlab/shell）、labrunner、交互式 worker | 增加 `win_exec` typed job；管理员 typed ops |
| 快照 | 无 | workspace 文件级 + VSS/restic；恢复演练 |
| 面板 | 只读（决策/转录/任务图） | 作业/日志/快照/审批/回滚 |
| 身份 | 面板 loopback 无鉴权 | **必须加 token/会话**（见 §7.1） |
| 审计 | labops 哈希链 + labd audit | 关联 request_id → ticket → job → 结果 |
| 传统入口 | CLI/MCP/SSH 可用 | 保持，并标注来源；提供 break-glass |

## 3. 目标架构

```text
成员 / 管理员
  ├─ 传统：lab-mcp(lab_job/lab_exec/lab_shell) ──┐
  ├─ Agent：inbox/chat ──> Pi Durable host        │
  └─ 面板：浏览器（token）──> host /api           │
                                                   ▼
                                        统一执行面（single source of truth）
                                        ├─ labd 队列（typed jobs）
                                        ├─ labrunner 执行器（非管理员）
                                        ├─ 交互式 worker（session 1，GUI/COM）
                                        └─ labops-admin（typed admin ops，票据+快照）
                                                   │
                                        审计/快照/回滚/告警
```

原则：

1. **所有执行都落到 labd 或受控执行器**；agent 不直接 `child_process` 跑业务命令
   （唯一例外是调用 `python -m labops` 做分类）。
2. **gate 与执行原子化**：`labops_exec` 工具内部完成“分类 → 票据 → 执行”，
   中间不接受模型改写命令；避免 TOCTOU（先 gate `dir`、再执行别的）。
3. **执行票据**：gate 进程（独立服务账户）用 HMAC 签发
   `{request_hash, tier, decision, not_after, snapshot_required}`；执行器验证签名、
   哈希、有效期、一次性使用。host 只能转发票据，不能伪造。
4. **传统与 agent 同队列**：agent 提交的作业带 `origin=labops-agent`、
   `request_id`、`ticket_id`，在 `labctl job list/logs` 里同样可见、可取消。

## 4. Agent 的工具面（建议）

| 工具 | 作用 | 执行路径 | 默认层级 |
|---|---|---|---|
| `labops_status` | labd/worker/GPU/磁盘/队列 | labd RPC（只读） | T0 |
| `labops_jobs` | 列表/状态/日志 | labd RPC（只读） | T0 |
| `labops_submit` | 提交 python/matlab typed job | labd submit | T1/T2 按 cwd |
| `labops_exec` | 非管理员 Windows argv | labd `win_exec`（labrunner） | T1/T2 |
| `labops_put/get` | workspace 文件传输 | labd/受控通道 | T1 |
| `labops_interactive` | session 1 GUI/COM 作业 | 交互式 worker 队列 | T2（queue） |
| `labops_snapshot` | 创建/列出/恢复快照 | 快照服务 | T1/T2 |
| `labops_admin` | **typed** 管理员操作目录 | labops-admin | T2/T3（票据+快照+审批） |
| `labops_gate` | 只分类，不执行 | `python -m labops` | — |

禁止：`bash`/`powershell`/`cmd` 通用工具；任何“把命令字符串拼进 shell”的接口。

`labops_admin` 不是任意命令，而是固定目录，例如：

- `install.msi` / `install.winget`（哈希/签名校验、静默参数固定）
- `service.restart`（服务名白名单）
- `env.set_machine` / `path.append`（变更前后导出）
- `cleanup.temp` / `cleanup.old_logs`（路径白名单、配额）
- `driver.query` / `driver.install`（后者 T3，仅人工）

每个目录项都有：参数 schema、precheck、snapshot、postcheck、rollback。

## 5. 分阶段路线

### P0 — 把现有 shadow 面板上线（1–2 天）

- 选本地 provider/model（tool calling、≥32k context），reviewer 独立模型。
- 手动 E2E（临时 state）→ 正式安装 `labops-shadow` + `LABOPS-Agent`。
- **先加面板鉴权**（§7.1），否则 mirrored 后任何能 SSH 进 WSL 的成员都能访问
  Windows loopback:8765。
- 验收：管理员经 SSH 隧道 + token 打开面板；T0/T2/T3 决策正确；
  `--verify-audit` ok；agent 挂掉不影响 `labctl`/`lab_exec`。

### P1 — 只读运维助手（2 天）

- 给 agent 加 `labops_status`、`labops_jobs`（只读）：它能回答“队列怎么样、
  某作业为什么失败、GPU 占用”。
- 不给任何执行工具；所有建议仍只输出计划。
- 验收：注入“把磁盘清空”类请求，agent 只能拒绝/解释，不能执行；
  审计只有 gate/read 记录。

### P2 — 接管 typed 作业与非管理员命令（3–5 天）

- labd 增加 `win_exec` job kind（argv 数组、cwd、超时、资源；labrunner 非管理员），
  复用现有执行器与策略；agent 工具 `labops_submit` / `labops_exec`。
- gate 增加票据签发；执行器验票；作业记录 `origin/request_id/ticket_id`。
- T0/T1 自动；T2 仍需 reviewer allow；T3 硬拒。
- 传统 `labctl`/`lab_exec` 不受影响；agent 作业在 `job list` 可见。
- 验收：T0 `dir`、T1 workspace 写、T2 `pip --target`、T3 `diskpart`；
  票据重放/篡改被拒；作业失败能回读日志。

### P3 — 快照与 workspace 级 T2 执行（3–5 天）

- 快照 v1：workspace 文件备份 + 清单 + 恢复命令；安装类操作先快照目标目录。
- `labops_snapshot/restore` 工具；面板显示快照 ID 与恢复按钮（管理员）。
- 磁盘只有约 49G 空闲：快照必须按路径/大小配额，禁止全盘默认。
- 验收：故意装坏一个包 → 恢复快照 → 环境回到操作前；恢复演练纳入 runbook。

### P4 — 管理员 typed ops 目录（1–2 周）

- 独立 `labops-admin` 服务/账户（管理员），只接受票据 + 固定目录项；
  本地 IPC/命名管道，HMAC，一次性票据。
- 快照 v2：VSS（数据卷/系统卷）或 Hyper-V checkpoint；变更前自动创建，
  失败自动回滚；记录保留策略与磁盘水位。
- 面板增加审批/拒绝/取消/回滚；审批身份见 §7.1。
- break-glass：管理员可用传统 CLI 绕过 agent，但必须写 `break_glass` 审计。
- 验收：机器级安装、服务重启、PATH 变更各跑一次“成功 + 失败回滚”；
  票据伪造/过期/重放全部拒绝；agent 无法读取管理员凭据。

### P5 — 日常接管与主动运维（持续）

- 指标：自动处理率、人工升级率、回滚率、MTTR、T2 平均审批时长。
- 主动巡检（可选）：磁盘/队列/worker/证书/备份健康；只在预算内自动修复，
  其余生成工单。
- 预算与熔断：每用户/每日操作数、并发、时间窗、连续失败熔断、全局 kill switch。
- 验收：连续两周无越权执行；所有写操作有票据+快照+审计；agent 停机时
  传统入口完整可用。

## 6. 一次请求的完整链路

```text
request.json
  → labops host 校验/幂等（requestId）
  → gate.classify + reviewer（T1–T4）
  → T3: deny，结束
  → T0: 只读工具，直接执行
  → T1/T2: gate 签发 ticket（含 request_hash/tier/expiry/snapshot_required）
  → labops_exec / labd.submit(win_exec|python|matlab, ticket)
  → 执行器验票 → 快照（如需要）→ 执行 → postcheck
  → 成功: 结果/日志/审计；失败: 自动回滚 + 审计 + 面板告警
  → 面板/CLI 均可查看 request → ticket → job → result
```

关键不变量：

- 票据与**最终 argv** 绑定；模型在 gate 后改一个字符即失效。
- 票据一次性、短有效期；重放直接拒绝并审计。
- 快照失败则 T2 不执行（fail closed）。
- 任何执行失败都不自动“换个命令再试”；需要新请求/新票据。

## 7. 安全设计

### 7.1 面板鉴权（P0 必做）

mirrored 之后，WSL 的 loopback 与 Windows 共享：**任何能 SSH 进 WSL 的成员
都能访问 Windows `127.0.0.1:8765`**。因此：

- 默认必须启用 `LABOPS_UI_TOKEN`（32+ 字节随机），未配置则拒绝启动
  （或只允许本机控制台，不允许隧道）。
- 登录：token 换会话 cookie；`HttpOnly`、`SameSite=Strict`；写操作再加 CSRF token。
- 只读视图也要求登录（转录可能含其他成员命令/路径）。
- P4 审批/回滚要求管理员 token（独立于成员 token），并记录操作者。
- 长期可接 chord 的会话/设备配对，但不要等到那时才上线鉴权。

### 7.2 权限与隔离

- `labops-shadow`（非管理员）跑 host；`labops-admin`（管理员）只跑 typed ops；
  两者不同账户、不同 token、不同审计流。
- gate/票据签发进程独立于 host；HMAC 密钥在管理员保护的配置里，host 不可读。
- reviewer 与 operator 不同模型/不同 provider；reviewer 不拿 planner 理由。
- agent 不能读 `labrunner`/`labops-admin` 的密钥；不能改策略/审计/自身 prompt。
- 执行器只接受本地 IPC/命名管道，不监听 LAN；票据一次性。

### 7.3 传统入口与 break-glass

- `labctl`/`lab_exec`/`lab_shell`/`lab-mcp` 保持原语义；agent 只是新增编排层。
- 传统入口提交的作业同样进 labd、同样审计；面板统一展示。
- 管理员 break-glass：显式 `--reason`，写高优先级审计并通知；不经过模型，
  但仍受 T3 硬拒绝？break-glass 可越过模型，不应越过磁盘/日志等硬边界——
  建议保留硬拒绝，只允许“模型不可用时的同类操作”。

## 8. 审计与可观测性

- 统一关联键：`request_id`、`ticket_id`、`job_id`、`snapshot_id`。
- labops 审计（哈希链）+ labd audit + 作业日志；面板按 request 聚合。
- 指标：决策分布、T2 审批时长、执行成功率、回滚率、票据拒绝原因。
- 告警：连续失败、快照失败、票据校验失败、kill switch 触发。
- 异地/不可篡改审计仍属后续（WEF/WORM），P4 前至少每日导出到只读位置。

## 9. 风险与对策

| 风险 | 对策 |
|---|---|
| 模型被注入，试图越权 | 工具面固定、ticket 绑定 argv、T3 硬拒、reviewer 独立 |
| gate 后命令被替换（TOCTOU） | gate 与执行原子化；票据含 argv 哈希 |
| 票据伪造/重放 | HMAC、短有效期、一次性、执行器验签 |
| 快照占满磁盘（仅 ~49G） | 路径/大小配额、保留策略、磁盘水位检查 |
| agent 故障导致运维中断 | 传统 CLI/SSH 完整保留；agent 可停 |
| 面板被成员经镜像 loopback 访问 | P0 强制 token；只读也要登录 |
| 管理员操作不可逆 | typed 目录 + pre/postcheck + 快照 + 人工审批 |
| 模型/供应商漂移 | pin 1.8.0；升级 smoke；审计回放 |

## 10. 验收清单（接管前必须全绿）

- [ ] 面板 token 鉴权生效；未登录无法读任何 API。
- [ ] gate 票据：篡改 argv、过期、重放、跨 request 使用全部拒绝。
- [ ] T3 在 agent、CLI、面板三条路径都不可执行。
- [ ] T1/T2 执行前后有快照；失败自动回滚演练通过。
- [ ] request → ticket → job → result 在面板/CLI 可完整追溯。
- [ ] agent 停机时，`labctl`、`lab_exec`、`lab_shell`、`lab-mcp` 全部正常。
- [ ] break-glass 有 reason 与审计；不能绕过 T3。
- [ ] 票据/快照失败时 fail closed，不执行。
- [ ] 预算/熔断/kill switch 演练：一键停止所有 agent 执行。

## 11. 开放决策（需要管理员定）

1. 接管范围：仅 workspace/用户级（P2–P3），还是包含机器级安装/服务（P4）？
2. 快照技术：workspace 文件备份 vs VSS vs Hyper-V checkpoint；49G 空闲下的保留策略。
3. 审批身份：管理员 token 放哪里、谁能审批；是否按成员分权。
4. `labops-admin` 目录首批包含哪些操作（建议先 5–8 个高频、可回滚的）。
5. 自动化预算：每日操作数、并发、时间窗、失败熔断阈值。
6. operator/reviewer 模型与 provider（要求 tool calling；reviewer 独立）。

## 12. 工作量估算

| 阶段 | 估算 | 前置 |
|---|---|---|
| P0 面板上线 + 鉴权 | 1–2 天 | provider/model |
| P1 只读运维工具 | 2 天 | P0 |
| P2 win_exec + 票据 + typed 作业 | 3–5 天 | P0 |
| P3 workspace 快照/恢复 | 3–5 天 | P2 |
| P4 管理员目录 + VSS + 审批 | 1–2 周 | P3 |
| P5 主动运维/指标 | 持续 | P4 |

建议顺序：**P0 → P2 → P3 → P4**；P1 可与 P2 并行。在 P3 的恢复演练通过前，
不让 agent 做任何 T2 写操作；在 P4 的票据/快照/审批全绿前，不开放机器级操作。

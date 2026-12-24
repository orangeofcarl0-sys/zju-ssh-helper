# Pi Durable 站侧运维 — 定位、边界与后续路线

> 状态：Stage D 已部署，并通过站侧 E2E（2026-12-11）与整机重启回归（2026-12-24，OpenCode Go）。
> 本文取代早期的“执行票据 + 沙箱 + 人工审批 + 管理员 typed ops（P4）”计划：按项目语义，
> 这些方向属于过度设计，已移入 §6「明确不做」。当前入口是 inbox / 面板请求入队 +
> 传统 CLI/SSH/MCP 并行；agent 只能经 gate 后调用 labd 的 typed/受控工具。

## 1. 项目语义（第一原则）

**自由、自动、最少约束、最少人员介入。**

- **自由**：成员日常操作尽量不被细粒度规则卡住。保留任意 Python（`labops_submit`）与
  `win_exec` 的 exe 级白名单；不做 per-verb/参数级白名单，不做 Python 脚本/参数限制；
  跨成员 cwd 只警告不拒绝。
- **自动**：T0 自动放行；T1（工作区内变更）自动放行并靠快照兜底；T2 由 gate 的
  reviewer 自动判定，`allow` 即提交执行；不设人工审批队列、pending 工单或“批准/拒绝”按钮。
- **最少约束与人员介入**：只保留 T3 硬拒绝、无 shell 工具与非管理员 `labrunner` 这一
  OS 边界；拒绝/失败返回可读原因；管理员只在机器级操作、系统故障或成功后的手工回滚时介入。
- **可审计、可回滚**：每次 gate/执行写哈希链审计并记录 `request_id`/`job_id`；
  T1/T2 写前快照 cwd，失败/超时自动回滚；成功但改错用管理员 CLI
  `labops-snapshot.ps1 -Restore <job_id>` 恢复。

## 2. 目标与非目标

目标：

- 成员/管理员通过 inbox 或面板提交请求，agent 查询状态/日志 → 逐条过 gate →
  调受控工具 → 报告 `job_id`/`state`/日志尾部；
- 覆盖 workspace 内及 `labrunner` 权限内的日常操作：Python 作业、白名单 Windows exe、
  workspace 包安装/修复、只读巡检；
- 传统入口不退化：`labctl`、`lab_exec`、`lab_shell`、`lab-mcp`、SSH 与 agent 共用
  同一队列/审计，agent 挂掉不影响它们；
- 面板提供 token 登录、决策/作业/日志/快照/转录视图与请求入队（不直接执行、无审批流）；
  多成员令牌只做归属（`request.user` 取登录身份，面板显示 `@member`，`request.submit`
  入审计），不做权限分级或隔离。

非目标（见 §6）：管理员 shell/凭据；T3 类操作；机器级安装/服务/驱动；细粒度执行白名单；
人工审批；硬成员隔离；HMAC 票据；沙箱/VSS；`labops-admin` 服务。

## 3. 架构（Stage D 实际）

```text
成员 / 管理员
  ├─ 传统：labctl / lab_exec / lab_shell / lab-mcp / SSH（不变）
  ├─ Agent：inbox / 面板请求 ──> Pi Durable host（labops-shadow，非管理员）
  │                                  │ tools = gate + status/jobs/logs + submit/exec/snapshot
  │                                  │ gate: python -m labops（classify + reviewer）
  │                                  │ 审计：decisions.jsonl 哈希链 + agent.sqlite
  │                                  └─ 仅 allow：SSH 强制命令 → WSL labops → labd submit
  └─ 面板：token 登录 → 只读视图 + 请求入队（不直接执行）
                                             ↓
                                   labd 队列（typed / win_exec）
                                             ↓
                                   Windows LAB-Executor（labrunner 非管理员）
                                   cwd 快照 → 执行 → 失败/超时自动回滚
```

原则：

1. 所有执行都落到 labd 或受控执行器；agent 不直接 `child_process` 跑业务命令
   （唯一例外是调用 `python -m labops` 做分类）。
2. 模型拿不到 raw shell；`labops_exec`/`labops_submit` 内部完成“gate → 仅 allow 提交”，
   模型不能改 gate 结果，也不能在 gate 后替换命令。
3. 传统与 agent 同队列；作业带 `origin`、`request_id`、`requested_by`，
   `labctl job list/logs` 同样可见。
4. 面板只把请求写入 inbox，执行由 agent 的 gate/工具链完成。

## 4. 工具面（Stage D 实际）

| 工具 | 作用 | 执行路径 | 层级 |
|---|---|---|---|
| `labops_gate` | 分类 + reviewer，不执行 | `python -m labops` | — |
| `labops_status` | labd 队列/worker/磁盘 | labd RPC | T0 |
| `labops_jobs` | 作业列表 | labd RPC | T0 |
| `labops_job_logs` | 日志尾部 | labd RPC | T0 |
| `labops_submit` | Python typed job（任意脚本/参数） | labd `python`（labrunner） | T2 |
| `labops_exec` | 白名单 Windows argv | labd `win_exec`（labrunner） | T0/T1/T2 |
| `labops_snapshot_list` | 快照列表（只读） | 本地快照目录 | — |

没有 `bash`/`powershell`/文件写/网络/GUI 工具，没有 steer/approve 端点。
旧提案中的 `labops_put/get`、`labops_interactive`、`labops_admin` 不实现：
文件传输、GUI/COM 与机器级操作继续走传统入口。

## 5. 当前执行边界（有意设计，不是缺口）

- **任意 Python**：作为 T2 交 reviewer 自动判定；`allow` 后以 `labrunner` 运行，
  不检查脚本内容。带快照的 pip 安装仅限制 `--target` 在 cwd 内并禁止
  `--user/--prefix/--index-url/--extra-index-url/--trusted-host/--find-links`。
- **`win_exec` exe 级白名单**：`argv[0]` 必须绝对路径且命中配置清单；拒绝
  `cmd/powershell/pwsh/wscript/cscript/mshta/rundll32/regsvr32/certutil/bitsadmin`
  等。不按子命令/参数二次限制——`git`、`tar` 等工具在 cwd 与权限内的行为都被允许。
- **跨成员路径**：`policy.validate_submit` 只返回 `warn` 仍 `allow`；成员共享是自由的
  组成部分，不做硬隔离。operator 可读全部作业/日志（面板是运维控制台）。
- **T3 硬拒绝**：磁盘/分区/引导、删 VSS/备份、清日志、Defender/防火墙/审计策略、
  服务/SYSTEM 任务、HKLM、takeown、WSL root、privileged 容器、编码 PowerShell、
  凭据导出等；reviewer 不能覆盖。
- **T4 / 未信任代码**：一律 `queue` 不执行；没有沙箱，也不引入沙箱；需要时由成员走
  传统管理员路径。
- **机器级操作**：安装 MSI/驱动/服务/计划任务、改 PATH/ACL/防火墙等不进入 agent 范围；
  继续由管理员用传统 CLI/SSH/RDP 或 `Public/Tools` 便携版处理。
- **OS 边界**：`labops-shadow` 非管理员跑 host；`labrunner` 非管理员跑作业；
  Job Object/超时限制资源；exec 输出有上限。

## 6. 明确不做（不是待办）

| 方向 | 结论 | 原因 |
|---|---|---|
| per-verb/参数级白名单、Python 脚本限制 | 不做 | 规则表达不了真实工作；合法请求被拒后成员卡住、管理员频繁介入，违背自由/最少介入 |
| 人工审批 / 工单 / pending / 面板批准按钮 | 不做 | 审批始终自动（reviewer）；T2 不设人工环节 |
| 成员硬隔离 / 跨成员 deny | 不做 | 共享工作站与跨成员协作是自由的一部分；保持 `warn` 即可 |
| HMAC 执行票据 / 独立签发服务 | 不做 | 当前单管理员、非管理员执行、workspace 范围下风险不匹配成本；`request_id`/`job_id` + 哈希链审计已足够关联 |
| 沙箱 / VSS / Hyper-V checkpoint | 不做 | 会拖慢/打断 pip、git、临时文件等正常工作流；`labrunner` 非管理员 + 快照够用；T4 不交给 agent 即可 |
| `labops-admin` 管理员 typed ops 服务 | 不做 | 机器级操作保持传统管理员路径，不把管理员权限引入 agent |

## 7. 风险与已接受取舍

| 风险/场景 | 取舍与兜底 |
|---|---|
| reviewer 放行的 Python 可在 `labrunner` 权限内做任何事（其他成员目录、外网、cwd 外写入） | 接受：自由优先；T3 硬拒 + 非管理员 OS 边界 + cwd 快照/回滚 + 哈希链审计；不做细分事前拦截 |
| 成功但结果错误 | 快照覆盖 cwd；管理员 `labops-snapshot.ps1 -Restore <job_id>` 恢复；不设人工审批队列 |
| 多成员共用一个 `ui_token` 时无法归因到人 | 用 `ui_users` 多令牌映射成员（只做归属）；不改变权限，也不加审批 |
| gate 决策与 labd submit 之间无签名票据 | 接受：单管理员、非管理员、workspace 范围；用 `request_id`/`job_id`/审计关联，不引入 HMAC 票据 |
| 快照占盘（约 49G 空闲） | 单任务上限 5GB、保留 10GB；默认 14 天/20GB 清理；超限 fail-closed |
| 模型/供应商漂移或 reviewer 故障 | pin 1.8.0 + smoke；reviewer 失败时给出原因并停止/重试，不叫人 |
| 机器级/系统级操作 | 不交给 agent；管理员传统路径；T3 硬拒 |

## 8. 后续路线（符合项目语义）

已完成（Stage D）：

- 面板 token 鉴权、WSL `labops` 身份 + `labops-bridge`、labd `operator` 角色；
- `win_exec`/Python 受控执行、cwd 快照、失败自动回滚、快照保留与手动恢复 CLI；
- 面板作业/日志/快照/决策/转录/任务图与请求入队；桌面入口与管理员配置快捷方式；
- 真实 provider E2E、T3 三路径拒绝、快照超限/回滚、整机重启回归与
  `verify-labops-boot.ps1` 全项通过；
- **成员身份（只做归属）**：`ui_users` 多令牌 → session 带 member，`request.user`
  由登录身份覆盖（表单自报无效），面板显示 `@member`，`request.submit` 入哈希链审计；
  不做权限分级、人工审批或成员隔离；
- **T1 自动放行**：工作区内变更不调用 reviewer，仍快照 cwd 并在失败时自动回滚。

主线待办已收尾。剩余仅为可选的降摩擦项（不引入新约束）：

- 拒绝原因可读、reviewer 故障时的自动重试/明确提示；
- 面板增加快照恢复入口（现有 `labops-snapshot.ps1` 已可用；仅管理员，避免误触）。

## 9. 验收现状

- [x] 面板 token 登录；未登录 API 401；只读视图也鉴权。
- [x] T3 在 agent、直接 labd `win_exec`、面板请求三条路径都拒绝。
- [x] T1 自动放行；T1/T2 写前有快照；失败/超时自动回滚；快照超限 fail-closed。
- [x] request → job → snapshot → result 在面板/CLI/审计可追溯。
- [x] agent 停机时 `labctl`/`lab_exec`/`lab_shell`/`lab-mcp` 正常。
- [x] 快照保留（14 天/20GB）与 `labops-snapshot.ps1` 手动恢复。
- [x] 整机重启回归与 `verify-labops-boot.ps1`（`ok=true, failed=0`）。
- [x] 哈希链审计 `--verify-audit` 与 labd `audit verify` ok。
- [x] 成员身份（只做归属）：多令牌登录、session 带 user、`request.user` 取登录身份、
  面板显示 `@member`、`request.submit` 入审计。

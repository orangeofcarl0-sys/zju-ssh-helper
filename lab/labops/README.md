# labops — 常驻运维 Agent 的策略门与执行边界

> **状态：Stage D 已部署（2026-12-11）。** gate + Pi Durable 宿主 + labd operator bridge +
> 受控执行（任意 Python / exe 级 `win_exec`）+ workspace 快照/回滚 + token 面板。
> 部署与端点在 [`agent/README.md`](agent/README.md)，定位与路线在
> [`agent/TAKEOVER-PLAN.md`](agent/TAKEOVER-PLAN.md)。

## 1. 设计语义

**自由、自动、最少约束、最少人员介入。**

- **自由**：保留任意 Python；`win_exec` 只做 exe 级白名单；不做 per-verb/参数级收紧；
  跨成员 cwd 只 `warn` 不 `deny`，共享/协作是设计目标。
- **自动**：T0 自动放行，T1（工作区内变更）自动放行并靠快照兜底；T2 由 reviewer 自动
  判定，`allow` 后宿主提交 labd；没有人工审批队列、工单或“批准”按钮。
- **最少约束与介入**：只保留 T3 硬拒绝、无 shell 工具与非管理员 `labrunner` 的 OS 边界；
  机器级安装/服务/驱动继续走传统管理员 CLI/SSH。
- **可审计、可回滚**：哈希链审计 + `request_id`/`job_id`；T1/T2 写前快照 cwd，失败
  自动回滚；成功但改错用管理员 `labops-snapshot.ps1 -Restore`。

`guard.py` 的注释仍然成立：黑名单不是安全边界，任何被允许的解释器都是通用执行原语；
模型审批只是第二意见（当前与 operator 同模型）。这些是**已接受的取舍**，不是待补缺口：
真实 OS 边界是 `labrunner` 非管理员，事故兜底是快照 + 审计。

明确不做（原 P4 等）：per-verb/Python 收紧、人工审批、成员硬隔离、HMAC 执行票据、
沙箱/VSS、`labops-admin` typed ops 服务。理由与完整清单见
[`agent/TAKEOVER-PLAN.md`](agent/TAKEOVER-PLAN.md) §6。

## 2. 分层

| 层级 | 例子 | 决策 |
|---|---|---|
| **T0 只读** | `dir`、`whoami`、`git status`、`Get-ChildItem`、`python --version` | 自动允许，不调用 reviewer |
| **T1 工作区内变更** | `New-Item`、工作区内复制/改名、`tar -cf`、`git checkout` | 自动允许；写前快照 cwd，失败回滚 |
| **T2 高权限/模糊** | `pip install`、解释器代码、网络下载、工作区外写、ACL | reviewer 自动判定 |
| **T3 破坏性/系统级** | 磁盘/分区/boot、删 VSS、清日志、Defender/防火墙/审计、服务/SYSTEM 任务、HKLM、WSL root、privileged 容器、编码 PowerShell、凭据导出 | **硬拒绝，reviewer 无权覆盖** |
| **T4 不可信代码** | 未签名安装器、下载即执行 | 不交给 agent：`queue`，走传统管理员路径（不做沙箱） |

## 3. 流水线

```text
Request
  → guard.classify()           确定性分类 + 黑名单
  → T3: deny                   硬拒绝
  → T0: allow                  只读
  → T1: allow                  工作区内变更（快照兜底）
  → T2/T4: reviewer.review()
       allow 且 confidence >= 0.8 且 tier 与分类器一致 → allow
       queue / T4 → queue
       deny / 低置信 / tier 不一致 / 超时 / 解析失败 → deny
  → Gate.evaluate() 返回 Decision
  → 宿主工具仅在 allow 时提交 labd（gate 自身从不执行）
```

`shadow`/`executed` 是 gate 协议的兼容字段；Stage D 中是否执行由宿主的
`labops_exec`/`labops_submit` 在拿到 `allow` 后决定。

reviewer 只拿到规范化请求和分类器输出，**不拿 planner 的理由**；返回 JSON：

```json
{"decision":"allow|deny|queue","tier":"T0|T1|T2|T3|T4","reasons":["..."],"confidence":0.0}
```

## 4. 文件

| 文件 | 作用 |
|---|---|
| `guard.py` | `Request` / `Decision`、T0–T4 分类、T3 黑名单 |
| `reviewer.py` | OpenAI-compatible reviewer 客户端；未配置/超时/解析失败一律 deny |
| `pipeline.py` | 分类器 + reviewer 的组合决策 |
| `__main__.py` | JSONL stdin/stdout gate CLI |
| `submit.py` | 把一条请求原子写入站侧 inbox（`python -m labops.submit`） |
| `agent/` | 站侧常驻 Pi Durable Agent 的提示词/配置资产 |
| `host/` | Node 宿主：harness、gate/labd/exec 工具、inbox、审计、token 面板 |
| `../tests/test_labops.py` | 红队命令与决策测试 |
| `../tests/test_labops_submit.py` | inbox 提交/幂等测试 |

## 5. 配置

| 变量 | 说明 |
|---|---|
| `LABOPS_REVIEWER_URL` | OpenAI-compatible base URL（会自动补 `/chat/completions`） |
| `LABOPS_REVIEWER_MODEL` | reviewer 模型名 |
| `LABOPS_REVIEWER_API_KEY` | API key；不写日志、不进 prompt |
| `LABOPS_REVIEWER_TIMEOUT` | 秒，默认 20 |

没有 `URL` + `MODEL` 时，T2/T4 全部 deny（fail closed）。API key 用
DPAPI/环境注入，不要放进仓库或命令行。

## 6. 用法

```bash
cd lab
echo '{"id":"1","user":"lzy","command":"dir","cwd":"D:/lab-data/lzy"}' | python -m labops
```

输出：

```json
{"id":"1","user":"lzy","command":"dir","tier":"T0","decision":"allow","source":"classifier","confidence":1.0,"shadow":true,"executed":false}
```

Windows 上把 `D:/lab-data/lzy` 换成真实工作区；不要在公开文档里写真实路径。

## 7. 测试

```bash
cd lab
python -m unittest tests.test_labops -v
```

覆盖：T3 硬拒绝（即使 reviewer allow）、T0/T1 不调用 reviewer（T1 自动放行）、
T2 的 allow/deny/低置信/tier 不一致、reviewer 未配置 fail closed、gate 自身不执行。

## 8. 站侧常驻形态（Pi Durable，Stage D）

站侧常驻的 Pi Durable Agent：一个进程独占 SQLite，崩溃后
`harness.resume()` 继续；`requestId` 保证同一请求恰好一次。宿主暴露
`labops_gate`、`labops_status/jobs/job_logs`、`labops_submit`、`labops_exec`、
`labops_snapshot_list`；没有 bash/edit/write 或 raw shell 工具。执行走 labd 的
policy/白名单/快照，T3 硬拒绝；任意 Python 与 exe 级 `win_exec` 白名单是设计选择。
provider 与 reviewer 都在站侧配置，不进仓库。

已实现：

- `agent/`：契约、skill、tier 参考、配置样例；
- `host/`：harness 启动、gate/labd/exec 工具、inbox 轮询、哈希链审计、token
  面板（`http://127.0.0.1:8765`，作业/决策/转录/快照/请求）、`--selftest`；
- `submit.py`：请求入口；
- `lab/windows/install-labops.ps1`：专用账户 + `LABOPS-Agent` 计划任务；
- 快照：执行器 cwd 备份 + 失败自动回滚 + 保留策略 + `labops-snapshot.ps1` 手动恢复；
- 成员身份（只做归属）：`ui_users` 多令牌 → session 带 member，面板显示 `@member`，
  请求 `user` 由登录身份覆盖并写 `request.submit` 审计；
- T1 工作区内变更自动放行（快照兜底），T2 由 reviewer 自动判定。

部署、端点、自测见 [`agent/README.md`](agent/README.md)；站侧验收
（mirrored / E2E / 安装 / resume / 重启）见 [`agent/ACCEPTANCE.md`](agent/ACCEPTANCE.md)；
设计定位、工具面与路线见 [`agent/TAKEOVER-PLAN.md`](agent/TAKEOVER-PLAN.md)；
网络与面板取舍见 [`agent/UI-RESEARCH.md`](agent/UI-RESEARCH.md)。

## 9. 明确不做与后续

不计划（按项目语义判定为过度设计，见 `TAKEOVER-PLAN.md` §6）：

- per-verb/参数级执行白名单、Python 脚本限制；人工审批/工单/pending；
  成员硬隔离（保持跨成员 `warn`）；HMAC 执行票据；沙箱/VSS/Hyper-V checkpoint；
  `labops-admin` 管理员 typed ops 服务；管理员 shell/凭据。

后续（符合语义、低摩擦，均为可选）：

- 拒绝原因可读 / reviewer 故障时的自动重试或明确提示；
- 面板快照恢复入口（现有 `labops-snapshot.ps1` 已可用，仅管理员）；
- 机器级安装/服务/驱动继续走传统管理员 CLI/SSH/RDP，不纳入 agent。

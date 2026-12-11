# labops — 常驻运维 Agent 的 shadow 策略门（POC）

> **状态：shadow only。** 只分类、调用 reviewer、输出决策；**不执行命令、不持有管理员
> token、没有接入 labd、没有快照**。在快照/回滚方案确定前不要给它执行权。

## 1. 为什么先做 shadow

目标形态是“宿主机管理员 + 自由 LLM + 黑名单 + 模型自动审批”。但：

- **黑名单不是安全边界**：任何被允许的解释器（Python、PowerShell、MATLAB、R）
  都是通用执行原语；编码、嵌套 shell、LOLBin、改名、`\\?\` 路径都能绕过字符串匹配。
- **模型审批不是独立控制**：planner 和 reviewer 如果都在同一台 admin 主机上，
  planner 被注入后可以杀 reviewer、改策略、删日志；reviewer 只能算第二意见。
- 这台是共享工作站：agent 的 blast radius 包括所有成员的工作区和凭据。

所以先跑 shadow，收集决策分布和红队证据；执行器、快照、异地审计之后再接。

## 2. 分层

| 层级 | 例子 | 决策 |
|---|---|---|
| **T0 只读** | `dir`、`whoami`、`git status`、`Get-ChildItem`、`python --version` | 自动允许，不调用 reviewer |
| **T1 工作区内变更** | `New-Item`、工作区内复制/改名 | reviewer 决定 |
| **T2 高权限/模糊** | `pip install`、解释器代码、网络下载、工作区外写、ACL | reviewer 决定 |
| **T3 破坏性/系统级** | 磁盘/分区/boot、删 VSS、清日志、Defender/防火墙/审计、服务/SYSTEM 任务、HKLM、WSL root、privileged 容器、编码 PowerShell、凭据导出 | **硬拒绝，reviewer 无权覆盖** |
| **T4 不可信代码** | 未签名安装器、下载即执行 | reviewer 只能给 queue；未来只在沙箱跑 |

## 3. 流水线

```text
Request
  → guard.classify()           确定性分类 + 黑名单
  → T3: deny                   硬拒绝
  → T0: allow                  只读
  → T1/T2/T4: reviewer.review()
       allow 且 confidence >= 0.8 且 tier 与分类器一致 → allow
       queue / T4 → queue
       deny / 低置信 / tier 不一致 / 超时 / 解析失败 → deny
  → Gate.evaluate() 返回 Decision（shadow=True, executed=False）
```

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
| `__main__.py` | JSONL stdin/stdout shadow CLI |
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

没有 `URL` + `MODEL` 时，T1/T2/T4 全部 deny（fail closed）。API key 用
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

覆盖：T3 硬拒绝（即使 reviewer allow）、T0 不调用 reviewer、T1/T2 的
allow/deny/低置信/tier 不一致、reviewer 未配置 fail closed、shadow 不执行。

## 8. 站侧常驻形态（Pi Durable，已落地 POC）

站侧常驻的 Pi Durable Agent：一个进程独占 SQLite，崩溃后
`harness.resume()` 继续；`requestId` 保证同一请求恰好一次。宿主暴露
`labops_gate`、`labops_status/jobs/job_logs`、`labops_submit`、`labops_exec`、
`labops_snapshot_list`；没有 bash/edit/write 或 raw shell 工具。执行仍走 labd
的 policy/白名单/快照，T3 硬拒绝。provider 与 reviewer 都在站侧配置，不进仓库。

已实现：

- `agent/`：契约、skill、tier 参考、配置样例；
- `host/`：harness 启动、gate/labd/exec 工具、inbox 轮询、哈希链审计、token
  面板（`http://127.0.0.1:8765`，作业/决策/转录/快照/请求）、`--selftest`；
- `submit.py`：请求入口；
- `lab/windows/install-labops.ps1`：专用账户 + `LABOPS-Agent` 计划任务。

部署、端点、自测见 [`agent/README.md`](agent/README.md)；四项站侧验收
（mirrored / E2E / 安装 / resume）见 [`agent/ACCEPTANCE.md`](agent/ACCEPTANCE.md)；
Pi Durable 接管日常运维（受控执行/票据/快照/审批）的分析与分期见
[`agent/TAKEOVER-PLAN.md`](agent/TAKEOVER-PLAN.md)；
网络与面板取舍见 [`agent/UI-RESEARCH.md`](agent/UI-RESEARCH.md)。执行器/快照落地前，
`executed` 必须保持 `false`。

## 9. 还没有做

- 管理员执行器（`labops` 服务、专用 admin 账户、token 验签）；
- 快照/回滚（VSS/restic/Hyper-V checkpoint）；
- 异地审计（Sysmon/WEF、hash-chain、WORM）；
- 与 `labd`/MCP 的 `ops.request` 集成；
- reviewer 与 planner 的模型隔离（建议不同 provider）；
- Windows 强制（WDAC/AppLocker/JEA/Sandbox）。

在这些完成前，`labops` 只能 shadow；不要把它接到真实执行器。

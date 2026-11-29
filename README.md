# zju-ssh-helper

> 课题组工作站的**一套东西**：客户端 SSH 助手 + 工作站编排层 + 接入文档。
> 本仓库为**私有 monorepo**，含真实地址、账户与运维记录；对外分发只走
> [`orangeofcarl0-sys/zju-ssh`](https://github.com/orangeofcarl0-sys/zju-ssh)（发布镜像，内容等于 `client/`）。

---

## 三条主线

| 目录 | 是什么 | 谁用 |
|---|---|---|
| **`client/`** | `zju-ssh`：把"任何网络下 `ssh 浙大工作站`"变成一条命令（zju-connect / aTrust 隧道 + SSH 配置） | 所有人（含公开用户） |
| **`lab/`** | `lab-orchestrator`：工作站侧 `labd` 队列 + Windows 执行器 + `lab-mcp`（4 个 MCP 工具） | 工作站管理员、组员的 agent |
| **`docs/`** | 接入手册、prompt、身份协定、网络调研、运维记录 | 组员 / 管理员 |

三者是**一条链**：`client` 负责"能不能连上"，`lab` 负责"连上之后怎么安全地跑作业"，
`docs` 负责"别人怎么照着做一遍"。

```
用户笔记本                                工作站 <WORKSTATION>
┌─────────────────────────┐             ┌──────────────────────────────┐
│ client/  zju-ssh        │  隧道/直连   │ lab/  labd（队列/策略/审计）   │
│   └ ssh zju ────────────┼────────────►│        └ labrunner 执行器      │
│ agent ── lab-mcp ───────┼──ssh 2222──►│        └ WSL sshd / 2222       │
└─────────────────────────┘             └──────────────────────────────┘
```

---

## 仓库结构

```
zju-ssh-helper/
├── client/                      # 对外发布子树（= 公开镜像的全部内容）
│   ├── zju-ssh.ps1  zju-ssh-gui.ps1  zju-common.psm1  zju-runner.ps1
│   ├── zju-ssh.sh               # macOS/Linux CLI
│   ├── monitor/ssh-log.ps1      # 服务端连接日志（可选部署）
│   ├── release/                 # 发布门 + 打包脚本
│   ├── bin/  dist/  Microsoft/  # 产物与缓存（gitignored）
│   └── README.md                # 产品说明（公开仓库的首页）
├── lab/                         # 工作站编排层
│   ├── labd/                    # 控制面：队列/调度/策略/审计（Python）
│   ├── lab-mcp/                 # 用户侧 MCP server（4 个工具）
│   ├── lab-guard/               # P2：危险动作拦截 / 回收站
│   ├── windows/                 # 执行器、安装脚本、Clash 守护
│   ├── deploy/                  # WSL 安装脚本、sudoers 模板、公钥
│   ├── bin/                     # labd / labd-client / labctl / lab-inventory
│   ├── tests/                   # pytest
│   └── README.md                # 工作站侧说明
├── docs/                        # 全部文档（索引见 docs/INDEX.md）
│   ├── INDEX.md
│   ├── MCP-ONBOARDING-MANUAL.md # 组员逐步手册（带截图）
│   ├── ONBOARDING-PROMPT.md     # 粘给 agent 的自助接入 prompt
│   ├── MCP-QUICKSTART.md        # 一页速览
│   ├── MCP-MEMBER-GUIDE.md      # 完整说明
│   ├── MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md
│   ├── NETWORK-ACCESS-RESEARCH.md
│   ├── P1-STATUS.md             # 当前阶段状态与踩坑
│   ├── images/onboarding/       # 手册截图
│   └── ops/                     # 本机运维笔记（工作站清单/交接/计划）
├── tools/sync-public.ps1        # client/ → 公开镜像仓库
└── .github/workflows/           # CI（工作目录 client/）
```

---

## 常见任务从这里进

| 我想… | 去这里 |
|---|---|
| 第一次配 MCP，照着做 | [`docs/MCP-ONBOARDING-MANUAL.md`](docs/MCP-ONBOARDING-MANUAL.md) |
| 让 agent 自己配 | 把 [`docs/ONBOARDING-PROMPT.md`](docs/ONBOARDING-PROMPT.md) 里的 prompt 粘给它 |
| 一页看完怎么用 | [`docs/MCP-QUICKSTART.md`](docs/MCP-QUICKSTART.md) |
| 查某个报错 | [`docs/P1-STATUS.md`](docs/P1-STATUS.md) 的「踩坑」段 + 手册 §10 |
| 在工作站上装 / 运维 | [`lab/README.md`](lab/README.md) |
| 改客户端或发版 | [`client/README.md`](client/README.md)、`client/release/` |
| 为什么这么设计 | [`docs/MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](docs/MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)、[`docs/NETWORK-ACCESS-RESEARCH.md`](docs/NETWORK-ACCESS-RESEARCH.md) |

---

## 发布模型（重要）

这个仓库是**私有**的，但它包含一个可公开分发的产品。两边的关系：

```
zju-ssh-helper（私有，本仓库）
  └── client/  ──tools/sync-public.ps1──►  orangeofcarl0-sys/zju-ssh（公开）
                                            内容 = client/* 平铺到根
                                            Releases = 打包脚本出的 zip
```

规则：

1. **只有 `client/` 能出这个仓库。** `lab/`、`docs/`、`docs/ops/` 永不进入公开镜像。
2. 发布门（`client/release/release-gate.ps1` §3 隐私门）**只在 `client/` 范围扫描**
   —— 它跑的是 `git ls-files`（在 `client/` 目录下执行，天然只看子树），
   所以 lab 文档里的真实 IP 不会让门变红，也不会随包泄露。
3. 公开发版：本仓库打 tag → CI 跑门 + 打包 → 上传 Release。
   同步镜像：`tools/sync-public.ps1`。

### 推送门禁（本地强制执行）

- **一次性启用**：`powershell -File tools\install-hooks.ps1`
  （设置 `core.hooksPath=.githooks`；每个 clone 要跑一次）。
- `.githooks/pre-push`：
  1. 目标是公开镜像（`zju-ssh`）→ **一律拒绝**，只能走 `tools/sync-public.ps1 -Push`；
  2. 未知远端 + 提交根目录含 `lab/`、`docs/`、`tools/`、`.githooks/` → 拒绝；
  3. 私有 `origin` → 放行。
- `tools/sync-public.ps1` 是第二道闸：**allowlist** 只允许 `client/` 的受控文件进入镜像，
  `lab/`、`docs/`、`config.json`、日志、临时文件一律中止。
- 本地已**移除 `public` remote**；即使以后重新添加，pre-push 仍会拦住。

> ⚠️ `origin` 是私有仓库（`zju-ssh-helper`），公开镜像是 `zju-ssh`（没有配置成 remote）。
> 任何时候都不要手动 `git push` 到公开镜像。

---

## 快速验证（工作站侧）

```bash
# WSL：控制面是否活着
/opt/lab/bin/labd-client --call hello '{}'
/opt/lab/bin/labd-client --call status '{}'

# Windows：执行器与防火墙守护
Get-ScheduledTask LAB-Executor, LAB-ClashSSHGuard | Select-Object TaskName, State
```

客户端侧：

```powershell
cd client
.\release\release-gate.ps1 -SkipSmoke   # 发布前必跑，全绿才发
.\smoke-test.ps1                        # 冒烟（含引号/就绪/密码不落盘回归）
```

lab 侧与文档：

```bash
cd lab && python -m unittest discover -s tests -v   # 恢复/保留/策略
bash lab/deploy/install-wsl.sh --dry-run --admin-user <你>   # 安装前先看配置
```

```powershell
.\tools\doc-lint.ps1   # 文档路径/版本/MCP JSON 与代码是否一致
```

---

## 约定

- **PowerShell 脚本一律 UTF-8 with BOM**（PS 5.1 会把无 BOM 的 UTF-8 当 ANSI，中文变乱码并破坏引号解析）。
- 不提交私钥、密码、真实凭据；`lab/deploy/keys/` 只放公钥与说明。
- 每次改动后跑一次 `client/release/release-gate.ps1`（至少 `-SkipSmoke`）。
- 改文档后跑 `tools/doc-lint.ps1`（CI 也会跑）：过期路径、版本字面量、MCP JSON 都会拦。
- 文档里的命令必须**实机验证过**才写进去；没验证的标注「未验证」。

---

*当前客户端版本 v1.5.1 · 工作站 labd 0.1.0 · lab-mcp 0.1.1*

# zju-ssh-helper

> 课题组工作站的**一套工具**：SSH 客户端 + `lab-mcp` + 站侧编排层 + 接入文档。
> **单仓库**（`client/` / `lab-mcp/` / `lab/` / `docs/`），当前 **public**；
> 公开前内容审计已完成（文本/截图/历史），CI 隐私门已改为阻断；
> 可见性变更前只需重跑审计与客户端门禁。
> 真实主机、账户、路径只放在独立私有仓库 `orangeofcarl0-sys/zju-ssh-group`
> （clone 到 `group/`，主仓库 gitignore）。

---

## 组成

| 路径 | 是什么 | 谁用 |
|---|---|---|
| **`client/`** | `zju-ssh`：把「任何网络下 `ssh 浙大工作站`」变成一条命令（zju-connect / aTrust 隧道 + SSH 配置） | 组员 / 公开用户 |
| **`lab-mcp/`** | 公开 MCP 工具：`lab_workstation` / `lab_plan` / `lab_job` / `lab_exec` / `lab_usage` / `lab_put` / `lab_get` / `lab_ssh` / `lab_shell`；纯环境变量，无隐私 | 组员的 agent |
| **`lab/`** | 站侧：`labd` 队列、Windows 执行器、部署脚本、单测 | 工作站管理员 |
| **`docs/`** | 接入手册、prompt、身份协定、网络调研、状态快照 | 组员 / 管理员 |
| **`group.example/`** | 私有 `zju-ssh-group` 仓库的模板/入口 | 管理员 |
| **`group/`** | 私有仓库 `zju-ssh-group` 的 clone（gitignored） | 管理员 |

`client/` 和 `lab-mcp/` 是公开工具；`lab/` 是站侧代码；`group/` 是独立私有仓库的 clone。

```
成员笔记本                                     工作站
┌────────────────────────────────┐              ┌──────────────────────────────┐
│ client/  zju-ssh（隧道）        │  隧道/直连   │ lab/  labd（队列/策略/审计）  │
│   └ ssh zju ───────────────────┼─────────────►│        └ labrunner 执行器     │
│ lab-mcp/ （agent 调 labd）      │──ssh 2222───►│        └ WSL sshd / 2222      │
└────────────────────────────────┘              └──────────────────────────────┘
```

---

## 先看哪一页

[课题组工作站接入与使用手册](docs/WORKSTATION-HANDBOOK.md) 从[申请个人 SSH 账号](docs/WORKSTATION-HANDBOOK.md#p1)和[获取 lab-mcp 安装包与配置](docs/WORKSTATION-HANDBOOK.md#p2)开始。组内包由管理员发放。自行下载时，在[本项目最新发布页](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest)的 Assets 中选一个 ZIP，另下载同页的 `SHA256SUMS.txt`。只安装 MCP 选 `lab-mcp-` 开头的独立包，需要图文手册、对话示例和 SSH 助手选 `zju-ssh-helper-v` 开头的完整包。两种公开包都需向管理员另领 `config.local.json`。

[核对工作站地址](docs/WORKSTATION-HANDBOOK.md#p3)后，校外接入可选 [aTrust](docs/WORKSTATION-HANDBOOK.md#p4)、[ZJU Connect](docs/WORKSTATION-HANDBOOK.md#p5) 或 [ZJU SSH Helper](docs/WORKSTATION-HANDBOOK.md#p7)。接通后[登记公钥与安装](docs/WORKSTATION-HANDBOOK.md#p9)，核对[本组 lab 的六项环境变量](docs/WORKSTATION-HANDBOOK.md#p10)，在 [Codex](docs/WORKSTATION-HANDBOOK.md#p11) 或 [Antigravity](docs/WORKSTATION-HANDBOOK.md#p13) 中配置并[验证连接](docs/WORKSTATION-HANDBOOK.md#p15)。另附[账号申请文字和 Agent 对话](docs/AGENT-PROMPTS.txt)。

| 你是 | 从这开始 |
|---|---|
| 组员，第一次接入 | [`docs/MCP-QUICKSTART.md`](docs/MCP-QUICKSTART.md) → [`docs/MCP-ONBOARDING-MANUAL.md`](docs/MCP-ONBOARDING-MANUAL.md) |
| 组员，刚拿到包 / 要更新 | [`docs/RELEASES.md`](docs/RELEASES.md) |
| 组员，日常查字段/排错 | [`docs/MCP-MEMBER-GUIDE.md`](docs/MCP-MEMBER-GUIDE.md) |
| 管理员，开户/发钥/回收 | [`docs/MCP-ADMIN-RUNBOOK.md`](docs/MCP-ADMIN-RUNBOOK.md) |
| 管理员，装机/重装 | [`lab/README.md`](lab/README.md) → [`lab/deploy/README.md`](lab/deploy/README.md) |
| 公开用户，用客户端 | [`client/README.md`](client/README.md) |
| 想把 `lab-mcp` 接到自己的 labd | [`lab-mcp/README.md`](lab-mcp/README.md) |
| 想了解全部文档 | [`docs/INDEX.md`](docs/INDEX.md) |

---

## 组员最短路径

正常使用**不需要 clone 仓库**。先看管理员给了你什么，二选一：

| 你手里有 | 走哪条 | 一句话 |
|---|---|---|
| `group-<ver>.zip` | **路线 B**（最省事） | 解压 → `cd lab-mcp` → 安装，配置已内置 |
| 公开 Release 链接 + `config.local.json` | **路线 A** | 解压 → 放 `group/` → `cd lab-mcp` → 安装 |

### 路线 B：管理员发的 group zip

解压后目录已经带好配置，不需要再要 `config.local.json`：

```text
<解压目录>\
├─ lab-mcp\
├─ group\config.local.json      ← 已内置
├─ docs\
└─ README.txt
```

```powershell
cd <解压目录>\lab-mcp
.\install.ps1 -User <你的Linux用户名>          # Windows
```

```bash
cd <解压目录>/lab-mcp
bash install.sh --user <你的Linux用户名>       # macOS / Linux
```

### 路线 A：公开 Release + 管理员单独发的配置

1. 打开
   [Releases](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest)，
   下载 `zju-ssh-helper-vYYYY.MM.DD.zip`（工具 + 文档）或 `lab-mcp-0.6.1.zip`
   （只要 MCP）。
2. 解压到独立目录，把 `config.local.json` 放到与 `lab-mcp/` **平级**的 `group/`：

   ```text
   <解压目录>\
   ├─ lab-mcp\
   └─ group\config.local.json
   ```

3. 安装：

   ```powershell
   cd <解压目录>\lab-mcp
   .\install.ps1 -User <你的Linux用户名>          # Windows
   ```

   ```bash
   cd <解压目录>/lab-mcp
   bash install.sh --user <你的Linux用户名>       # macOS / Linux
   ```

安装器会校验配置与 `lab_mcp.py` 的 SHA256、复制到本机可写目录、生成
`mcp-config.json`。配置里带 `workspace_root` 时还会生成个人工作区
`LAB_WORKSPACE`，`lab_job` 省略 `cwd` 时默认用它。把配置合并进 MCP 客户端后
**重启客户端**；`-Test` / `--test` 可顺手跑一次 `hello`（需要先按手册预置 `known_hosts`）。

> 两种包的区别：group zip 内置配置、只走私聊；公开包不含配置，需要管理员另发
> `config.local.json`。只有开发/贡献者才需要 `git clone`。
>
> 只要客户端：下载 `zju-ssh-v1.5.1-windows.zip` / `-macos.zip`，解压到专用目录
> （zip 根目录就是文件），不需要 `group/`。见 [`docs/RELEASES.md`](docs/RELEASES.md) 路线 C。

**配置集中**：工作站地址/端口只存在于 `group/config.local.json`；成员不手抄。
两条路线的逐步操作、校验、更新与安装期排错见
[`docs/RELEASES.md`](docs/RELEASES.md)；`group/` 的入口见
[`group.example/README.md`](group.example/README.md)。

完整步骤、期望输出、故障排查：见 [`docs/MCP-ONBOARDING-MANUAL.md`](docs/MCP-ONBOARDING-MANUAL.md)。

---

## 仓库结构

```text
zju-ssh-helper/
├── client/                      # 客户端产品（公开质量）
│   ├── zju-ssh.ps1  zju-ssh-gui.ps1  zju-common.psm1  zju-runner.ps1
│   ├── zju-ssh.sh               # macOS/Linux CLI
│   ├── monitor/ssh-log.ps1      # 服务端连接日志（可选部署）
│   ├── release/                 # release-gate / package / notes-template
│   └── README.md
├── lab-mcp/                     # 公开 MCP 工具（纯 env，无隐私）
│   ├── lab_mcp.py
│   ├── install.ps1  install.sh  # 读 group/config.local.json，生成 MCP 配置
│   ├── config.example.json      # 占位符模板
│   ├── SHA256SUMS.txt
│   └── tests/
├── lab/                         # 站侧（labd / Windows 执行器 / 部署）
│   ├── labd/  windows/  deploy/  bin/  tests/
│   └── README.md
├── group.example/               # 私有 group/ 的模板（提交）
│   ├── README.md
│   └── privacy.example.json
├── group/                       # 私有仓库 zju-ssh-group 的 clone（gitignored）
├── docs/                        # 文档
│   ├── INDEX.md
│   ├── RELEASES.md              # Release 资产 / group zip / 更新
│   ├── MCP-QUICKSTART.md / MCP-ONBOARDING-MANUAL.md / MCP-MEMBER-GUIDE.md
│   ├── MCP-ADMIN-RUNBOOK.md / ONBOARDING-PROMPT.md
│   ├── MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md / NETWORK-ACCESS-RESEARCH.md
│   └── P1-STATUS.md
├── tools/
│   ├── build-release.ps1        # GitHub Release 资产
│   ├── build-lab-mcp.ps1        # 公开工具 zip
│   ├── build-group.ps1          # 私有组内 zip
│   ├── public-privacy.ps1       # public 前审计
│   ├── doc-lint.ps1             # 文档一致性门
│   └── install-hooks.ps1
├── .githooks/pre-push
└── .github/workflows/ci.yml
```

---

## 站侧速查

```bash
# WSL：控制面是否活着
/opt/lab/bin/labd-client --call hello '{}'
/opt/lab/bin/labd-client --call status '{}'
```

```powershell
# Windows：执行器与防火墙守护
Get-ScheduledTask LAB-Executor, LAB-ClashSSHGuard | Select-Object TaskName, State
```

部署与运维见 [`lab/README.md`](lab/README.md)、[`lab/deploy/README.md`](lab/deploy/README.md)。

---

## 公开状态与隐私边界

- 本仓库当前是 **public**；公开前审计已完成：
  - 工作树文本：`tools/public-privacy.ps1` **0 blockers**；
  - 截图：旧 `docs/images/onboarding/` 已移除，文档不再包含真实账号/地址/路径；
  - Git 历史：全部提交无私有值、无 `docs/ops`、无泄露截图；作者邮箱为 GitHub noreply。
- **私有值不在主仓库**：真实 IP、机器名、内部账户、主机指纹、运维记录在独立私有仓库
  `orangeofcarl0-sys/zju-ssh-group`；主仓库只把它的 clone 放在 gitignored 的 `group/`。
- `tools/public-privacy.ps1` 扫描**跟踪文件 + 未跟踪但未忽略的文件**，用通用规则 +
  `group/privacy.local.json` 的精确规则检查：

  ```powershell
  .\tools\public-privacy.ps1            # 有 blocker 时退出码非 0
  .\tools\public-privacy.ps1 -WarnOnly  # 只报告
  ```

- 后续维护：改代码后重跑 `public-privacy.ps1` 与 `client/release/release-gate.ps1`；
  发布走 GitHub Releases，见 [`docs/RELEASES.md`](docs/RELEASES.md)。
- 旧的公开镜像 `orangeofcarl0-sys/zju-ssh` 已删除，不再提供历史 Release；
  后续版本只随 Releases/组内 zip。

---

## 推送门禁

- **一次性启用**：`powershell -File tools\install-hooks.ps1`（设置 `core.hooksPath=.githooks`）。
- `.githooks/pre-push`：只允许 `zju-ssh-helper`；已删除的 `zju-ssh` 和任何未知远端都会被拒绝。
- 公开可见性变更不是 `git push` 能完成的事；先跑 `public-privacy.ps1`，再在 GitHub 设置里改。

---

## 快速验证

```powershell
cd lab-mcp
python -m unittest discover -s tests -v   # MCP 单测
```

```powershell
cd client
.\release\release-gate.ps1 -SkipSmoke     # 客户端质量/隐私门
```

```bash
cd lab && python -m unittest discover -s tests -v   # 恢复/保留/策略
bash lab/deploy/install-wsl.sh --dry-run --admin-user <你>   # 安装前先看配置
```

```powershell
.\tools\doc-lint.ps1
.\tools\build-lab-mcp.ps1      # 公开工具 zip
.\tools\build-group.ps1        # 私有组内 zip（需要 group/config.local.json）
.\tools\build-release.ps1      # GitHub Release 资产（干净工作树上）
```

---

## 约定

- **PowerShell 脚本一律 UTF-8 with BOM**（PS 5.1 会把无 BOM 的 UTF-8 当 ANSI）。
- 不提交私钥、密码、真实凭据；`lab-mcp/` 与 `client/` 里不允许出现真实地址/账户。
- `group/` 不入库；真实值只放那里，并自行备份。
- 改代码/文档后跑 `tools/doc-lint.ps1`；改客户端后再跑 `release-gate.ps1`。
- 文档里的命令必须**实机验证过**才写；没验证的标注「未验证」。

---

*当前客户端版本 v1.5.1 · 工作站 labd 0.1.0 · lab-mcp 0.6.1*

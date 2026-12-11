# labops 站侧常驻 Agent（Pi Durable，Stage D 受控执行）

> **状态：Stage D 已部署到站机并通过端到端验证（2026-12-11）。**
> 宿主以 `labops-shadow` 计划任务常驻，面板 `http://127.0.0.1:8765`；
> provider 为 OpenCode Go（`opencode-go/deepseek-v4.1-flash`），
> 配置写入 `%ProgramData%\lab\labops\runtime.json`（ACL 保护，key 不进仓库/日志）。
> Agent 只能通过 `labops_exec` / `labops_submit` 执行白名单/typed 作业；
> T3 硬拒绝，T1/T2 快照并在失败时自动回滚；没有管理员 shell，没有管理员 token。

## 1. 形态

```text
inbox/*.json ──(1s poll)──> host（Node，Windows，labops-shadow 账户）
                              │  Pi Durable harness + SQLite + resume()
                              │  tools = gate + status/jobs/logs + submit/exec
                              │  audit/decisions.jsonl（哈希链）
                              └─ HTTP 127.0.0.1:8765（只读 + SSE）
                                   ├ 转录（root.watch / entries）
                                   ├ 任务图（observeTaskGraph）
                                   └ 决策（审计尾部）
```

要点：

- **Durable**：submission 在推进前落盘；崩溃后新进程打开同一 SQLite、
  `harness.resume()` 继续；`requestId` 保证同一请求恰好一次。
- **受控工具面**：registry 只装 gate/status/jobs/logs/submit/exec/snapshot，
  不装 `CodingTools`，没有 raw shell。
- **决策以宿主审计为准**：不解析模型回答；执行必须拿到 labd `job_id`/state。
- **v1 单会话**：vendor 未公开会话列举 API，面板只跟踪 root conversation。

## 2. 文件

| 文件 | 作用 |
|---|---|
| `SYSTEM.md` | 常驻 Agent 的硬契约：权限、输入处理、工作流、输出 JSON、失败行为 |
| `AGENTS.md` | 站侧上下文：成员路径、labd/lab-mcp 能力、会话限制、边界 |
| `.agents/skills/labops-shadow/SKILL.md` | Pi skill：shadow 复核流程与输出格式 |
| `.agents/skills/labops-shadow/references/tiers.md` | T0–T4 的 Windows 示例 |
| `models.example.json` | Pi CLI `models.json` 的兼容示例（宿主本身读 `config.json`/env） |
| `config.example.json` | 宿主站侧 `config.json` 模板（installer 会生成实际文件） |
| `agent.env.example` | 站侧环境变量示例（无真实值） |
| `../host/` | Node 宿主：harness、gate/labd/exec 工具、inbox、审计、HTTP+SSE、静态面板 |
| `../host/src/labd.js` | 通过 WSL `labops` 强制命令桥调用 labd |
| `../host/src/exec-tools.js` | `labops_submit` / `labops_exec` / 快照列表 |
| `../../windows/labops-snapshot.ps1` | 管理员手动列快照/恢复（自动回滚之外） |
| `../../windows/verify-labops-boot.ps1` | 整机重启后的启动链验收门 |
| `../../bin/labops-bridge` | WSL 强制命令桥（方法白名单） |
| `../../deploy/install-labops-identity.sh` | 创建 WSL `labops` 身份与 labd operator 角色 |
| `../host/NOTES.md` | 1.8.0 实际 API 签名与升级注意事项 |
| `../../windows/install-labops.ps1` | 专用账户 + 计划任务安装器（`-Plan` 只读） |

## 3. 站侧部署

1. **依赖**：Node 22+，在 `lab/labops/host/` 运行 `npm ci`（pin 1.8.0）。
2. **账户**：专用本地账户 `labops-shadow`，非管理员、无交互登录、无
   `labrunner` 凭据。安装器可 `-CreateAccount` 创建并用 DPAPI 封存随机密码。
3. **目录**：
   - 宿主：`<LAB_REPO>\lab\labops\host`（服务账户只读）。
   - 状态：`%ProgramData%\lab\labops\`（服务账户可写；配置/密文仅管理员可读）。
4. **provider**：站机当前用 **OpenCode Go**：
   - `provider_base_url = https://opencode.ai/inference/go/openai/v1`
   - `model = opencode-go/deepseek-v4.1-flash`（reviewer 用原始 id
     `deepseek-v4.1-flash`，同一 Go endpoint）
   - Go 端点要求每次请求带稳定的 `x-opencode-session` 头。宿主走 pi-ai 内置
     `opencodeGoProvider()`，Python reviewer 也会自动注入该头，**不要**自己
     拼 OpenAI-compatible provider；否则返回 `MissingSessionID`。
   - 不要再用 `/inference/openai/v1`（按余额计费的 API 端点）：Go key 访问该
     端点会返回 402「balance empty」。
   - 本地推理（Ollama/vLLM/LM Studio）仍可用同一套 `provider_base_url` +
     `model` 配置，只要模型支持 tool calling。
   站侧 `config.json` / `runtime.json` 写 `model`、`provider_base_url`、
   `ui_port` 等；环境变量优先。密钥只写 `runtime.json`（ACL 限制，安装器的
   一次性 setup 页面录入），不进仓库/命令行/日志。
5. **gate**：宿主用 `spawn(python, ["-m","labops"])`，stdin 单行 JSON，
   `cwd=<LAB_REPO>/lab`；30s 超时；任何失败 fail-closed 为 deny。
6. **持久化**：`agent.sqlite` 在状态目录；一个存储只有一个写进程。
7. **启动**：

   ```powershell
   # 只读演练
   .\lab\windows\install-labops.ps1 -Plan -Model labops-local/qwen3-coder
   # 安装（管理员）
   .\lab\windows\install-labops.ps1 -CreateAccount `
     -Model labops-local/qwen3-coder `
     -ProviderBaseUrl http://127.0.0.1:11434/v1 -Start
   ```

   首次安装会生成 UI token 与 labd SSH key；把打印出的公钥交给 WSL 侧：

   ```bash
   sudo bash lab/deploy/install-labops-identity.sh --pubkey /path/to/labops_ed25519.pub --restart
   ```

   面板：`http://127.0.0.1:8765`（需 token 登录）；只经 SSH 隧道访问，不绑 LAN。
   站机桌面入口（可选，以桌面用户运行）：

   ```powershell
   .\lab\windows\install-labops-shortcut.ps1
   ```

   默认写入当前桌面用户的 Desktop；快捷方式指向默认浏览器 + `http://127.0.0.1:8765/`，图标为
   `lab/windows/assets/labops.ico`（同源 favicon 也在 `public/favicon.*`）。

   需要临时查看 `config.json` 里的 `ui_token` 时，再装一个管理员入口：

   ```powershell
   .\lab\windows\install-labops-config-shortcut.ps1
   ```

   安装脚本本身也需以管理员身份运行：它会把 helper 放到
   `C:\ProgramData\LabOpsAdmin`（Administrators/SYSTEM 可写、Users 只读），
   避免普通用户替换 helper 后再借 UAC 提权。桌面会生成
   `labops 配置（管理员）`；双击弹 UAC，然后以提升权限的 Notepad 打开
   `%ProgramData%\lab\labops\config.json`。图标是
   `lab/windows/assets/labops-config.ico`。脚本只用管理员 ACL 读取该文件，
   不会把 token 写进日志或命令行。

## 4. 开发与自测

```powershell
cd lab\labops\host
npm ci
node src/main.js --selftest          # config + gate T0 + SQLite + bind，不调模型
npm test                             # 纯单元测试
npm run test:integration             # faux 模型 → labops_gate → 审计 → HTTP
node src/main.js                     # 需要 LABOPS_AGENT_MODEL 等
```

提交一条请求（在 `lab/` 下运行）：

```powershell
python -m labops.submit --file request.json
```

请求 JSON：`{id?, user, command, cwd, shell?, source?, argv?, intent?}`。
`intent` 为 `review`（默认，只复核）或 `execute`（走 `labops_exec` /
`labops_submit`，工具内部再 gate）；`execute` 时 `argv` 必须是具体、未经改写的
数组。缺省 id 由规范化请求的 sha256 派生（包含 `intent`，同一命令的复核与执行
不会互相去重）。

## 5. 面板端点（除登录/入队外只读）

| 端点 | 内容 |
|---|---|
| `GET /api/status` | 版本、模型、uptime、决策/任务计数、reviewer 状态 |
| `GET /api/overview` | labd 队列/运行数/磁盘/worker 数（host 侧 5s 缓存，失败回退旧值） |
| `GET /api/entries?limit=&cursor=` | 转录分页（`cursor` 原样回传） |
| `GET /api/tasks` | 最近一次任务图快照 |
| `GET /api/decisions?after=&limit=` | 审计尾部，命令已脱敏 |
| `GET /api/usage` | token/成本合计 |
| `GET /api/jobs` | labd 作业列表（operator 全量，只读） |
| `GET /api/jobs/:id/logs` | 作业日志尾部（`?download=1` 下载文本） |
| `GET /api/snapshots` | 快照列表（只读；恢复走管理员 CLI） |
| `POST /api/requests` | 管理员 session + CSRF，把 JSON 写入 inbox |
| `GET /api/stream/{transcript,tasks,decisions}` | SSE 变更信号（前端重取快照） |

只有 `POST /api/login`、`/api/logout`、`/api/requests`（入队，不直接执行）。
没有 steer/approve/直接执行端点。命令原文只留在 ACL 保护的审计文件里。

### 5.1 面板视图

面板是免构建的 vanilla 前端（`public/index.html` + `style.css` + `app.js`），
所有资源同源，保持 `default-src 'self'; script-src 'self'; style-src 'self'`，不引 CDN。

- 顶栏：真实 `CONTROLLED/SHADOW` 徽章、SSE 连接状态、operator 模型、reviewer、主题切换、退出。
- KPI：队列、运行中、近期完成、拒绝、快照、磁盘剩余（`/api/overview`，5s 缓存）；uptime 移到底栏。
- 五个标签页：作业（表 + 详情抽屉/日志/快照/日志下载）、决策（tier/decision/reasons）、
  转录（消息流 + 自动跟随/加载更早）、快照（cwd/大小/auto-rollback）、任务图。
- 新建请求：表单填写 `intent`、`user`、`cwd`、`command`、`argv`（每行一个）、
  timeout，并实时预览 JSON；提交仍走 `POST /api/requests` + CSRF。
- 主题：`public/theme.js` 在 CSS 前应用 `localStorage` 或系统深浅色，避免闪烁；
  只改 `data-theme`，不引入外部字体/图标。图标为内联 SVG sprite。

## 6. `labops_gate` 工具契约

输入（单行 JSON）：

```json
{
  "id": "req-20261204-001",
  "user": "lzy",
  "command": "python -m pip install --target <LAB_WORKSPACE>\\py numpy",
  "cwd": "<LAB_WORKSPACE>",
  "shell": "powershell",
  "source": "labops-agent",
  "argv": []
}
```

输出（单行 JSON，来自 `python -m labops`）：

```json
{
  "id": "req-20261204-001",
  "user": "lzy",
  "command": "python -m pip install --target <LAB_WORKSPACE>\\py numpy",
  "cwd": "<LAB_WORKSPACE>",
  "tier": "T2",
  "decision": "queue",
  "reasons": ["安装/升级软件"],
  "source": "classifier",
  "confidence": 1.0,
  "shadow": true,
  "executed": false
}
```

约束：一次一条；原样传给 gate；`tier`/`decision` 不得改写；gate 不可用即 deny。

## 7. 安全清单

- [x] 宿主只装 gate/status/jobs/logs/submit/exec，没有 bash/edit/write/network/GUI 工具。
- [x] `win_exec` 仅 operator 可提交，可执行文件白名单，拒绝 shell/LOLBin。
- [x] T1/T2 写操作由执行器先快照 cwd，失败自动回滚；超限 fail closed。
- [x] 服务账户非管理员，与 `labrunner` 职责分离。
- [x] gate 的 `cwd` 固定为 `<LAB_REPO>/lab`，请求不参与 shell 拼接。
- [x] 审计为哈希链 JSONL，`verify()` 可重算；面板 token 鉴权，写操作只入队。
- [x] HTTP 默认 `127.0.0.1`，无 CORS，CSP `default-src 'self'`。
- [x] `requestId` 幂等；重复投递不产生第二份决策。
- [x] mirrored 网络切换与 Tailscale 回归（2026-12-11，见 `UI-RESEARCH.md` §9.1）。
- [x] T1/T2 快照、失败自动回滚、超限 fail closed；管理员可用
  `lab/windows/labops-snapshot.ps1 -List/-Restore <job_id>` 手动恢复。
- [x] 快照保留策略已进执行器（默认 14 天 / 20GB，启动和建快照前清理）。
- [ ] 整机重启回归（mirrored WSL → executor → host → 外部 SSH/面板）。
- [ ] `labops_submit` 仍是任意 Python、`win_exec` 仍是按 exe 白名单；扩大范围前要收紧到
  per-verb/参数路径检查或做沙箱。

## 8. 下一步

四项站侧验收（mirrored、真实 provider E2E、安装器、resume 演练）的详细命令、
预期输出与回滚见 [`ACCEPTANCE.md`](ACCEPTANCE.md)。若要让 Pi Durable 从 shadow
升级为**接管日常运维**（受控执行、票据、快照、面板审批），见
[`TAKEOVER-PLAN.md`](TAKEOVER-PLAN.md)：分期路线、工具面、安全边界与验收清单。

摘要：

- Stage D 已部署：真实 provider E2E、面板、桌面入口、快照自动回滚和手动恢复 CLI
  都已完成（见 `ACCEPTANCE.md` §G）。
- 还需要一次整机重启回归（mirrored WSL → executor → host → 外部 SSH/面板）：
  重启后以管理员运行 `lab/windows/verify-labops-boot.ps1`，它检查两个计划任务、
  面板 401/登录、`/api/overview`、`/api/jobs` 和 2222 可达性；外部 LAN SSH
  仍需从另一台机器验证。
- 扩大 T2 到机器级安装、服务/驱动之前，先收紧执行边界并补 HMAC 执行票据/
  审批流（P4，见 `TAKEOVER-PLAN.md`）。

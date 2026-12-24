# labops 站侧可视化界面（内置 Pi Durable）— 方案调研

> **定位说明（2026-12-24）**：本文是面板最初“只读 shadow”阶段的调研与取舍记录。
> Stage D 已落地 token 登录、请求入队、受控执行与快照；下文的“shadow 阶段”
> “第二阶段”“只读”“人工介入”等均为当时的阶段语境。当前项目语义（自由、自动、
> 最少约束、最少人员介入）与边界见 [`README.md`](README.md) §0 与
> [`TAKEOVER-PLAN.md`](TAKEOVER-PLAN.md)。
>
> 状态：方案已落地为 POC（`../host/`）。这里是调研与取舍记录；实现细节见
> [`README.md`](README.md) 与 [`../host/NOTES.md`](../host/NOTES.md)。
> 最初目标是工作站上的**只读**可视化端口：打开页面就能看到常驻 shadow Agent
> 正在处理什么请求、gate 的 tier/decision、任务图和用量；不提供任何
> "批准并执行"按钮。
> 前置阅读：[`README.md`](README.md)（Pi Durable 宿主形态）。

## 1. 目标与约束

| 维度 | 要求 |
|---|---|
| 展示内容 | 会话/请求列表、逐条 gate 决策（tier/decision/reasons/confidence）、任务图、token/成本、审计尾部 |
| 交互 | shadow 阶段**只读**；无 steer/approve；后续阶段再加受控动作 |
| 用户 | 第一阶段：管理员（本机或 SSH 隧道）；第二阶段：成员各自视图 |
| 宿主 | 与 Pi Durable harness 同机；harness 进程独占存储，UI 不得成为第二个写者 |
| 数据不出站 | 默认本地推理；页面不展示 provider 密钥；命令里的 secret 按 SYSTEM.md 脱敏 |
| 稳定性 | UI 崩溃不能影响 harness；不要为了画图引入第二个执行路径 |

## 2. Pi Durable / chord 已有的接入面（事实清单）

来源：`earendil-works/pi` 仓库 `packages/durable/README.md`、`packages/durable/test/examples/`、
`packages/chord/README.md`、`packages/coding-agent/docs/rpc.md`（均为 MIT）。

**durable 侧（harness 进程内可用）**

| API | 作用 | 对 UI 的意义 |
|---|---|---|
| `harness.value.observeConversation(id, observer, ctx, { min })` | 会话视图的同步观察者 | 转录流式渲染的单一数据源（例 `36-durable-views.ts`） |
| `harness.value.observeTaskGraph(observer, ctx)` | 任务图视图 | "正在做什么"一屏展示 |
| `ConversationTranscript` + `root.watch(ctx, { min, max })` | 窗口化订阅 + 断线 resume/gap 补齐/`loadEarlier` 分页 | 聊天式页面的标准做法（例 `31-transcript.ts`） |
| `session.watchDoc(Doc, convId, ctx)`；`defineDoc()` | typed、版本化 JSON 文档，原子提交 | 把 gate 决策存成结构化 doc，UI 直接读，不必解析转录（例 `04-watches.ts`） |
| `harness.snapshot(Doc, convId, ctx)` | 读 doc 当前值 | 首屏渲染 |
| `root.entries(query, limit, undefined, ctx)` | 分页读转录 | 历史回看 |
| `harness.usage(ctx)` | token/成本合计 | 用量卡片 |
| `root.submit(..., { requestId })`；`whenBusy: "steer"/"reject"` | 幂等提交；忙时 steer/排队/拒绝 | 第二阶段"追问/催办"的原语（shadow 阶段禁用） |
| watch 回调语义 | `value`+增量 `ops`，回调不重叠，>10k ops 自动全量替换 | SSE/WebSocket 直接转发 `ops` 即可，客户端折叠 |

**chord 侧（把 harness 暴露给浏览器的官方路径）**

- `chord/host`：`createHost` + facet；durable 可直接跑在 chord store 里
  （`StoreStorage.open`/`openStore`，例 `36-durable-views.ts`），
  `self.follow(attach)` 把 durable 视图变成 watchable，`self.derive([view, graph], ...)`
  保证一次 commit 只算一帧。
- 传输：`webSocketLink` / HTTP links endpoint；`createHttp` 自带安全基线与 authenticator。
- 服务端 app 形态：`startServer`（会话、登录、设备配对、按地址导入/导出）。
- 浏览器端：`@earendil-works/chord/web` 的 `startPage`（页面骨架、主题/语言跟随）、
  `@earendil-works/chord/react` 的 `HostProvider / useHold / useWatch / useLive`。
- 已知坑（`packages/chord/docs/durable-observers/book.md`）：durable 在 storage
  commit 内 adopt、之后才发布视图；跨两个视图的 derive 可能"撕裂"一次 commit，
  官方倾向把 host listener 排到 adopt 后的单个微任务。UI 只读场景影响小，
  但做"决策+任务图"同帧展示时要记住这一点（详见 §9.2）。

**参考实现（同一仓库）**

- `packages/durable/test/examples/36-durable-views.ts`：durable 视图 → chord watchable → 每帧 UI 摘要。
- `13-chat.ts` / `31-transcript.ts` / `20-late-join.ts`：聊天 UI 的数据面样板。
- `44-approval-gate.ts` / `39-ask-a-person.ts`：第二阶段"人工介入"的原型（现在不用）。
- 博客 `earendil.com/posts/pi-durable/`：multiplayer 客户端 attach 即 chord 路径。

## 3. 候选方案

| 方案 | 做法 | 优点 | 缺点 | 适配 shadow 阶段 |
|---|---|---|---|---|
| **A. 进程内 HTTP+SSE（无 chord）** | harness 进程里起 `node:http`：静态单页 + `/api/*` JSON + SSE 转发 watch ops | 代码量最小、零前端构建、无额外大依赖；与 writer 同进程，读的是同一份视图 | 自己写鉴权/会话；chord 的登录/配对白送的东西要手搓 | ★★★ 最匹配：只读、管理员、先跑通 |
| **B. chord 应用（官方 multiplayer 路径）** | durable 跑在 chord store；facet `follow/derive` 视图；`startServer` + `startPage` + React | 会话/登录/设备配对/React 绑定现成；天然支持多客户端与后续 steer | chord 处于实验期，API 面大、文档是 slices；对"只读看板"偏重 | 第二阶段（成员视图、受控动作）再上 |
| **C. 独立只读 viewer（SQLite readOnly）** | 另一进程 `readOnly: true` 打开同一 SQLite，轮询渲染 | UI 与 writer 完全解耦，最抗崩溃；无需改宿主 | 无实时事件（轮询）；要自己解析存储结构，跨版本易碎 | 备选/兜底，不作为主路径 |
| **D. coding-agent RPC + 通用 UI** | `pi --mode rpc` JSONL stdio 驱动 Pi CLI；或 `export_html` 导出静态转录 | RPC 协议文档完整，适合"临时驱动一个 pi 会话" | 面向单会话 coding-agent，不是常驻 durable harness；没有多会话/任务图/幂等提交 | 不选；仅当要临时人工调试时用 `export_html` 看导出 |
| **E. 外部观测平台（OTel/LangSmith 类）** | 把事件转发到第三方面板 | 现成 UI | 数据出站、看不到 durable 原生状态、与"内置"要求冲突 | 拒绝（最多将来给审计做导出格式） |

结论：**A 起步、B 规模化**。A 用最少代码验证数据面（视图/文档/用量）和访问方式；
等 shadow 进入成员可见、或需要 steer/approve 的第二阶段，再迁到 chord 的
会话/登录与 React 绑定。两者共用同一套 durable 视图 API，A 的 `/api` 语义可以直接搬进 B 的 facet。

## 4. 方案 A 的接口草案（实现时再定稿）

```text
GET /                     单页静态面板（无构建，vanilla JS/ESM）
GET /api/conversations    会话列表（id、最近活动、overall 状态）
GET /api/conversations/:id/entries?before=  分页转录（root.entries）
GET /api/conversations/:id/decisions      读 labops 决策 doc（snapshot）
GET /api/tasks            任务图（observeTaskGraph 当前值）
GET /api/usage            token/成本（harness.usage）
GET /api/audit?tail=      labops 审计 JSONL 尾部（宿主写的带哈希链文件）
GET /api/stream           SSE：转发 observeConversation/observeTaskGraph 的 value+ops 帧
```

- 决策数据：在 conversation 里维护 `defineDoc("labops/decisions")`：
  `{ requests: [{ requestId, user, command(redacted), tier, decision, confidence, reasons, at }] }`。
  UI 读 doc 而不是解析转录；转录只作原文回看。
- SSE幀直接透传 durable 的 `value+ops`，前端按 watch 语义折叠；
  断线用 `transcript.resume` 的思路补齐（页面重载即全量刷新，最简单）。
- **明确不做的端点**：任何 `POST /steer|approve|cancel`。第二阶段若开放，
  必须走 chord 会话身份 + 策略门 + 审计，而不是 HTTP 裸端点。

## 5. 端口与访问方式

绑定 `127.0.0.1:<LABOPS_UI_PORT>`（建议 8765，可配置），不开防火墙。远端查看：

| 途径 | 说明 | 备注 |
|---|---|---|
| **SSH 隧道（推荐）** | 成员/管理员用现成 SSH 身份 `ssh -L 8765:127.0.0.1:8765 <station>` | 鉴权复用现有密钥；注意隧道目标取决于 `Host lab` 指向的 sshd（Windows OpenSSH 还是 WSL sshd）：若经 WSL sshd，目标是 Windows 宿主 loopback，WSL2 默认 NAT 下 `127.0.0.1` 不通，需要 Windows OpenSSH 转发或 WSL `networkingMode=mirrored` |
| Windows OpenSSH 直接转发 | 若成员可用 Windows 侧 sshd，`-L` 直达 Windows loopback | 最干净；确认 lab-exec 的 forced command 不会挡 port-forward |
| LAN + Bearer token | 绑定 LAN + 固定 token + 反代 TLS | 仅当隧道方案被运维否决；shadow 阶段不建议 |

站机实测（2026-12-08）：`wslinfo --networking-mode` 返回 `nat`；`Host lab`/`LAB_PORT`
默认 2222 落在 **WSL sshd**（成员文档 `LAB_PORT` 默认值与故障排查一致）；
站机为 Windows 11 25H2（10.0.26200）+ WSL 2.6.3。**2026-12-11 已切到 mirrored
并完成回归**（详见 §9.1）。

## 6. 安全清单（UI 专属）

- [x] 端点集合固定；无 steer/approve/直接执行端点；写端点仅登录/登出与请求入队。
- [x] 进程以 `labops-shadow`（非管理员）运行；UI 不得请求提权。
- [x] 页面不渲染 provider 密钥、系统提示词原文；命令展示按 SYSTEM.md 脱敏。
- [x] **面板鉴权**：mirrored 后 WSL 与 Windows loopback 共享，
      任何能 SSH 进 WSL 的成员都能访问 `127.0.0.1:8765`；已启用
      `LABOPS_UI_TOKEN`/会话，只读视图也要登录。见 [`README.md`](README.md) §3/§5。
- [x] 成员身份（只做归属/审计）已实现：`ui_users` 多令牌 → session 带 member，面板显示
      `@member`，`request.user` 取登录身份；权限仍相同，面板对登录者显示全部作业/日志。
- [x] 同源部署，无 CORS 放开；静态资源加基本 CSP（`default-src 'self'`）。
- [ ] UI 自身的访问（谁在何时看了什么）写入审计 JSONL。
- [x] SSE 断线重连不做自动"补发历史命令"，防止把未脱敏内容刷进新上下文。

## 7. 实现风险与待验证

三个主要坑（WSL 隧道回环、chord 视图撕裂、实验期 API 漂移）的逐项展开见 §9；
此处只列其余待验证项。

1. **会话枚举 API**：`harness-conversations.test.ts` 暗示有列举接口，
   名称/签名需在读码时确认。
2. **StoreStorage vs openNodeSqliteStorage**：走 chord 才需要前者；方案 A 用后者。
3. **文档 doc 在 Harness 形态下的创建/提交入口**：示例多用 `createSession`，
   Harness 侧入口需确认。
4. **大量转录的内存占用**：JSONL 后端全量进内存；站侧应直接用 SQLite 后端。

## 8. 最小验证 spike（已实现）

以下步骤已经落地并跑通，留作升级回归清单：

1. `npm ci`（`lab/labops/host/`，pin 1.8.0）✅
2. `Harness.open(openNodeSqliteStorage(...))` + `harness.resume()` ✅
3. faux model 提交一次 gate 工具调用，`observeConversation` 出帧 ✅
   （`test/spike.mjs`；注意 faux 工具调用需要 `stopReason: "toolUse"`）
4. `node:http` + 静态页 + SSE 变更信号 ✅
5. `/api/usage`、`/api/tasks` 只读端点 ✅
6. 实际签名与本文档差异回填 `../host/NOTES.md` ✅

集成冒烟 `test/integration/host-smoke.mjs` 覆盖：faux 模型 → 真实
`labops_gate` → 哈希链审计 → HTTP/SSE → `executed:false`。

实现时的两个收敛（与早期草案不同）：

- **SSE 只发变更信号，不转发 durable ops**：前端收到 `{kind, rev}` 后 250ms
  去抖重取快照。这样不需要在浏览器里实现 ops 折叠，撕裂更不可见。
- **v1 只跟 root conversation**：1.8.0 没有公开的会话列举 API；需要多会话时
  再按 `NOTES.md` 的待验证项扩展。

## 9. 三大坑详解

### 9.1 WSL 隧道回环：`ssh -L` 的目标在 sshd 侧解析

**机制。** `ssh -L 8765:127.0.0.1:8765 lab` 里，`127.0.0.1:8765` 是由 **sshd**
（不是本机 ssh 客户端）去连接的地址。成员的 `Host lab` 落在站机 `:2222` 的
**WSL sshd**（`LAB_PORT` 默认 2222；成员文档 F1 故障排查同样以 2222 为准），
所以隧道目标是在 **WSL 内部**解析的。而站机 WSL 当前是 `nat` 模式
（实测 `wslinfo --networking-mode` → `nat`，2026-12-08）：WSL2 是独立 VM，
它自己的 `127.0.0.1` 是 VM loopback；Windows→WSL 方向的 localhost 转发默认开启
（labd socket 隧道正是 Windows ssh 客户端 → WSL sshd → WSL 内 unix socket，
方向正确），但 **WSL→Windows 的 loopback 默认不通**。可视化端口若按原计划跑在
Windows 宿主上，成员隧道恰恰逆着默认方向，`-L` 会连接被拒。

**候选解法（按推荐排序）。**

| 解法 | 做法 | 取舍 |
|---|---|---|
| **B. Windows 宿主 + mirrored 网络（首选，根治）** | 站机 `.wslconfig` 加 `[wsl2] networkingMode=mirrored`，WSL 与 Windows loopback 双向互通，隧道照旧 | 站机 Windows 11 25H2（10.0.26200）+ WSL 2.6.3 满足资格；需管理员一次性改动 + `wsl --shutdown` 维护窗口；与 TUN 类 VPN 的共存需实测（站机有 Tailscale，见下）。runbook 见下 |
| **A. 宿主放 WSL（回落方案）** | harness/gate/UI 都在 WSL：member 隧道 `-L 8765:127.0.0.1:8765 lab` 原生可用 | shadow 阶段不需要 Windows API——gate 是纯 stdlib 的字符串分类，reviewer 走网络；systemd 栈与 labd 同源；不新增 Windows 账户。注意 `agent.sqlite` 放 WSL ext4（如 `/var/lib/lab/labops/`），**不要放 `/mnt/d`**（9p 文件系统对 SQLite 锁与性能都有坑）。将来执行器在 Windows 侧作为独立服务，被 harness 经 labd 式通道调用，与现有"执行器拉作业"同构。代价：若选此路，`agent/README.md` §3 的 Windows 服务账户/`%ProgramData%` 部署段要改写成 WSL/systemd 版（未提交，改动便宜） |
| **C. Windows 宿主 + Windows OpenSSH 转发** | 成员 `-L` 经 Windows OpenSSH 直达 Windows loopback | 成员密钥当前只以 labrunner forced-command 形态授权；为隧道单开"仅端口转发"账户需要 Match/PermitOpen 精细控制，Windows OpenSSH 对这些指令的支持度要验证；shadow 阶段不值得 |
| **D. LAN 绑定 + token** | UI 绑 LAN，token 鉴权 | 已否决（§5） |

**决策（2026-12-08）：用户选定镜像方案（B，根治）。2026-12-11 已执行并通过回归。**
切换脚本：[`../../windows/apply-wsl-mirrored.ps1`](../../windows/apply-wsl-mirrored.ps1)
（`-Action Check|Apply|Rollback`，失败自动回滚）。详细验收见
[`ACCEPTANCE.md`](ACCEPTANCE.md) §A。

**实测结果（2026-12-11）。**

- `wslinfo --networking-mode` → `mirrored`；外部 `ssh -p 2222` 可连；
- labd/labd-exec-tcp active，执行器在线，真实 python 作业输出 42；
- GPU、DNS、Tailscale（BackendState Running）正常；
- `ZJU-WSL-PortProxy` 任务保持 **Disabled**，2222 由 WSL sshd 直接绑定；
  `netsh portproxy` 为空；
- `verify-wsl-loopback.ps1 -Port 8765` → `LOOPBACK_OK`（面板隧道前提成立）；
- 新增 `LABOPS-WSL-Boot`（用户 `a`，AtLogOn + 5 分钟）解决重启后 WSL 不自动启动；
- 两个实测坑：`wsl --shutdown` 后 docker-desktop 可能仍显示运行，等待逻辑
  必须只盯默认发行版；Windows 访问自己 LAN IP:2222 可能是 hairpin 误判，
  成员路径要从另一台机器验证。

**官方事实（learn.microsoft.com `wsl-config`，2026-12-08 查证）。**

- 开关：`%UserProfile%\.wslconfig` 的 `[wsl2]` 节，`networkingMode=mirrored`；
  需 Windows 11 22H2+（站机 25H2/10.0.26200 满足），WSL 2.6.3 满足。
- **mirrored 下 `127.0.0.1` 双向恒通**（宿主↔容器）；`hostAddressLoopback=true`
  只是额外允许经宿主分配的 LAN IP 互访——我们用不到，不加。
- `localhostForwarding` 在 mirrored 下被忽略（它只管 NAT 模式的 Windows→WSL 方向）。
- `firewall=true`（默认）时 Windows 防火墙 + Hyper-V 专用规则会过滤 WSL 流量；
  站机已有 `vEthernet (WSL (Hyper-V firewall))` 适配器。本次切换未被拦截。
- 改动生效需 VM 完全停止后重启（`wsl --shutdown`）。

**站机现状（实测 2026-12-11）。**

- `wslinfo --networking-mode` → `mirrored`。
- `.wslconfig` 保留原 `memory=24GB`、`processors=24`、`swap=8GB`，新增
  `networkingMode=mirrored`。
- 运行 WSL 的是管理员账户（`.wslconfig` 放它的 profile）。
- **Tailscale Tunnel 仍 Up**，BackendState Running；mirrored 下未发现断连。
- 有线网口 Up；成员访问 2222 由 WSL sshd 直接监听 0.0.0.0。

**runbook（已由脚本执行；手工步骤见 `ACCEPTANCE.md` §A.3）。**

1. `labctl job list` 确认无运行/排队作业；公告成员。
2. `apply-wsl-mirrored.ps1 -Action Check` 记录基线。
3. 维护窗口内 `apply-wsl-mirrored.ps1 -Action Apply`：备份 `.wslconfig`、
   停执行器、停用 portproxy 任务、删 2222 代理、写 mirrored、重启 WSL、
   验证、启动执行器；失败自动回滚。
4. 外部机器复核 `ssh -p 2222`；站机复核 `verify-wsl-loopback.ps1 -Port 8765`；
   回归 labd/执行器/GPU/DNS/Tailscale。
5. 回滚：`apply-wsl-mirrored.ps1 -Action Rollback`（恢复 `.wslconfig`、
   重建 2222 代理、启用 portproxy 任务、启动执行器）。

**决策门。** 2026-12-11 全绿 → 正式采用镜像方案，UI 绑 Windows loopback，
`agent/README.md` 部署段维持 Windows 落位。若将来回滚 NAT，仍可转方案 A
（宿主放 WSL）；镜像方案对方案 A 的落位同样无害。

### 9.2 chord 视图撕裂：一次 commit 的两个视图可能不同帧到达

**机制。** durable 的提交分两步：写侧在 storage commit 内 `adopt(seq)`，
但 conversation view / task graph 的**发布**发生在 storage resolve 之后，
且各自通过独立的 WatchHandle 在自己的微任务里投递。方案 A（durable 自持
SQLite + 自写 HTTP）正是这种组合：两个观察者两条微任务流，浏览器可能先收到
"工具调用条目"、下一帧才收到"对应任务"，或相反——瞬时不一致（tearing）。
`packages/chord/docs/durable-observers/book.md` 记录了该问题，官方修复方向是
把 host listener 排到 `adopt` 之后的一个微任务、先于观察者入队；落地与否需读码确认。

**对方案 B 的影响较小**：durable 跑在 chord store（`StoreStorage`）里时，
`adopt` 发生在 chord 的同步 commit 步骤，chord flush 时 derive 一次算完——
例 `36-durable-views.ts` 正是声称"一次 commit 一帧"。撕裂主要是"chord 观察
durable 自持存储"的组合问题。

**只读面板的影响分级。** 大多数情况下是 cosmetic：两个面板各渲各的流，
稍后自然对齐。只有"决策 doc 与任务图同帧强一致"这类展示才需要对策。

**对策（按代价排序）。**
1. 接受瞬态：前端不做跨视图 join；SSE 事件尽量带上 commit seq（若帧里可取），
   便于排查顺序。
2. 服务端单流化：UI 只订一个派生摘要，服务端在两个观察回调里折叠进同一状态对象，
   以"后到为准"推合并帧。
3. 强一致：用 `waitForIdle` / `afterPublish`（book.md 提到的 API，签名需确认）
   在 commit 边界同步后快照两个视图再推帧；或直接走方案 B 的 StoreStorage 路线。

**方案 A 的落地设计（防撕裂优先，read-only 阶段即可定稿）。**

- **UI 结构规则：一个数据源一个面板，不做跨视图 join。** 决策（doc）、转录
  （conversation view）、任务图（task graph）三个面板各订各的流——撕裂只在
  跨视图 join 时可见，分开渲染后不可见。
- SSE 按视图分端点：`/api/stream/transcript/:id`、`/api/stream/tasks`、
  `/api/stream/decisions`（doc watch）；每个事件尽量带 commit `seq`/`rev` 便于排查。
- 初始加载走快照端点（`harness.snapshot` / `root.entries`）；**重连=全量刷新**
  （最简单、天然一致；`transcript.resume`/`fillGap` 留作后续优化）。
- usage 走轮询快照（30s 一次），不进流。
- 第二阶段若需要"决策+任务图"同帧（动作面板）：首选迁 chord `StoreStorage`
  （方案 B，derive 天然一次一帧）；或核实 `afterPublish`/`waitForIdle` 签名后，
  在 publish 边界快照双视图再推帧。

**spike 验证法。** 提交一个"写工具条目 + 派生任务"的组合 commit，逐帧打印
`(seq, view revision)`，观察两流的到达顺序与可否对齐；结论回填本节。

**前端还要吃的 watch 语义。** 回调不重叠（期间多次 commit 折叠成下一帧）、
累计 >10k ops 自动改发全量替换 `["r", value]`、`failed` 不会由 durable 发出
（失败直接 `closed`）——SSE 客户端必须处理 closed → 重连 → 全量刷新。

### 9.3 实验期 API 漂移：版本、存储与运行时三处都可能动

**变动证据。** 发布博客明确 "API may still change"；chord 的 docs 全是
slice/decision 设计文档；本调研实测 `packages/coding-agent/src/experimental/`
只剩 `source-resolver.ts`——博客里 v1.0 描述的 durable/vacation 示例已整体搬走，
目录级漂移真实发生过。npm 现状（2026-12-08 查询）：
`@earendil-works/pi-durable` / `pi-ai` / `chord` 均为 **1.8.0**（monorepo 统一发布）。

**风险面与对策。**

| 风险面 | 表现 | 对策 |
|---|---|---|
| JS API 面 | `Harness.open` 参数、watch options、doc 在 Harness 形态的入口与示例（`createSession`）不一致 | spike 时把真实签名记进 `host/NOTES.md`；全部 vendor 调用收敛到 `host/src/views.ts`、`host/src/gate.ts` 一类 adapter，升级只动一处 |
| 存储兼容 | durable 更换/迁移 SQLite schema，旧 `agent.sqlite` 打不开 | 升级前备份 `agent.sqlite`；升级后先用**只读副本**试开；durable 未承诺跨版本 schema 稳定，按"每次升级都可能迁移"对待 |
| 运行时 | 示例用 `--conditions=source --experimental-strip-types` 跑 TS；Node 版本/strip-types 行为随版本变 | 生产预编译（tsc/esbuild）或验证 Node 24 默认 strip-types 后再裸跑；服务账户固定一个 Node LTS |
| 供应链/egress | 站侧装包要外网；实验期包的修复节奏不可控 | `npm pack` 预下 tarball 或内网镜像；只在升级窗口开 egress；`package.json` 精确 pin `1.8.0`（不用 `^`）+ 提交 lock |

**落地策略。**
1. pin `1.8.0` + lock 入库（host 目录）。
2. 升级门：一个 smoke（MemoryStorage + faux model 走 `open/resume/submit/
   snapshot/usage` 五个核心 API）通过才允许升版本。
3. API 白名单：只用 `open / resume / submit / snapshot / usage /
   observeConversation / observeTaskGraph / entries / defineDoc`，不碰深水区。
4. 漂移哨兵：每月 diff 一次上游 `packages/durable/test/examples/` 目录
   （示例是 API 漂移最快的信号），有变再决定是否跟进升级。
5. UI 数据面自持：dashboard 只依赖我们的 `/api` 语义（§4），vendor API 变动
   被限制在宿主 adapter 内，前端与提示词资产不动。

## 10. 来源

- `packages/durable/README.md`、`packages/durable/test/examples/{04,13,19,20,31,36,44}-*.ts`
- `packages/chord/README.md`、`packages/chord/docs/durable-observers/book.md`
- `packages/coding-agent/docs/rpc.md`、`docs.pi.dev`（skills/models/configuration）
- `earendil.com/posts/pi-durable/`（Pi Durable 发布说明）
- npm registry（2026-12-08：三包均 1.8.0）
- learn.microsoft.com `wsl-config`（mirrored 开关、loopback 恒通、Hyper-V 防火墙）
- 站机实测：2026-12-08 `nat`；2026-12-11 切到 `mirrored` 并回归通过。
  Windows 10.0.26200；WSL 2.6.3.0；`.wslconfig` 含 memory/processors/swap + mirrored；
  网卡含 Tailscale Tunnel（Up）、`vEthernet (WSL (Hyper-V firewall))`

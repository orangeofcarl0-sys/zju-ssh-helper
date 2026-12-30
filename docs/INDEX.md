# 文档索引

> 按「你是谁 / 你要干什么」找，不用按文件名猜。
> 本文件同时定义**文档分工**：同一事实只在一处维护，其他地方引用。

---

## 0. 占位符

公开文档里的占位符：

| 占位符 | 含义 |
|---|---|
| `<LAB_HOST>` | 工作站地址 |
| `<LAB_USER>` | 成员的 Linux 用户名 |
| `<LAB_WORKSPACE>` | 成员个人工作区（工作站 Windows 路径，如 `<DATA_ROOT_WIN>\<LAB_USER>`） |
| `<ADMIN_USER>` | 管理员的 Linux/Windows 账户 |
| `<HOST_FINGERPRINT>` | SSH 主机 ed25519 指纹 |
| `<工作站邮箱>` / `<AGENT_MAILBOX_ADDRESS>` | 站侧 Agent Mail 邮箱地址 |
| `<DATA_ROOT>` / `<DATA_ROOT_WIN>` | 共享数据根（WSL / Windows 视角） |
| `<PYTHON_BASE>` | 公共 Python 解释器 |
| `<CONDA_ENVS>` | conda 环境目录 |
| `<MATLAB>` | MATLAB 可执行文件 |
| `<LAB_HOME_WIN>` | Windows 侧 lab 安装目录 |
| `<WORKSTATION>` | 工作站机器名 |
| `<CAMPUS_NET>` / `<CAMPUS_SUBNET>` | 校园网 / 实验网段 |
| `<SSH_RULE_NAME>` | 防火墙规则名 |
| `<JOB_ID>` / `<uid>` | 作业 ID / 用户 ID |

真实值只在私有仓库 `zju-ssh-group`（clone 到 `group/`，主仓库 gitignore）。
公开文档不写真实值；示例地址用 RFC 5737 保留段（如 `192.0.2.10`）。

---

## 1. 按角色找文档

### 我是组员，第一次接入

[课题组工作站接入与使用手册](WORKSTATION-HANDBOOK.md) 从[邮件申请个人 SSH 账号](WORKSTATION-HANDBOOK.md#p1)和[获取 lab-mcp 安装包与配置](WORKSTATION-HANDBOOK.md#p2)开始。先请管理员把你的发件邮箱加入自助申请名册，再用该邮箱向工作站邮箱发送 `[lab-enroll] 新账号` 申请邮件；一次性邀请回信中的登记脚本会自动建号、登记公钥、准备个人工作区并下载校验解压组内包。完整步骤与实机截图见[第 17 页邮件自助申请与开通演示](WORKSTATION-HANDBOOK.md#p17)。需要单独更新 lab-mcp 时，在[本项目最新发布页](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest)的 Assets 中选一个 ZIP，另下载同页的 `SHA256SUMS.txt`；只安装 MCP 选 `lab-mcp-` 开头的独立包，需要图文手册、对话示例和 SSH 助手选 `zju-ssh-helper-v` 开头的完整包，沿用登记脚本生成的 `group/config.local.json`。

[核对工作站地址](WORKSTATION-HANDBOOK.md#p3)后，校外接入可选 [aTrust](WORKSTATION-HANDBOOK.md#p4)、[ZJU Connect](WORKSTATION-HANDBOOK.md#p5) 或 [ZJU SSH Helper](WORKSTATION-HANDBOOK.md#p7)。接通后按[一次性邀请登记并安装](WORKSTATION-HANDBOOK.md#p9)运行登记脚本，核对[本组 lab 的六项环境变量](WORKSTATION-HANDBOOK.md#p10)，在 [Codex](WORKSTATION-HANDBOOK.md#p11) 或 [Antigravity](WORKSTATION-HANDBOOK.md#p13) 中配置并[验证连接](WORKSTATION-HANDBOOK.md#p15)。另附[邮件申请模板和 Agent 对话](AGENT-PROMPTS.txt)。

| 顺序 | 文档 | 时间 | 说明 |
|---|---|---|---|
| 1 | [`MCP-QUICKSTART.md`](MCP-QUICKSTART.md) | 3 分钟 | 先判断要做什么 |
| 2 | [`RELEASES.md`](RELEASES.md) | 5 分钟 | 选哪个资产、两条获取路线、校验/安装/更新 |
| 3 | [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) | 30 分钟 | **照着做**，每步有期望输出 |
| 4 | [`ONBOARDING-PROMPT.md`](ONBOARDING-PROMPT.md) | 1 分钟 | 懒人路线：把 prompt 粘给 agent |
| 5 | [`../lab-mcp/README.md`](../lab-mcp/README.md) | 2 分钟 | MCP 工具本体与环境变量 |
| 6 | [`../group.example/README.md`](../group.example/README.md) | 2 分钟 | 私有 `group/` 配置怎么拿 |

### 我是组员，日常使用

| 需求 | 去哪 |
|---|---|
| 工具集怎么用 | [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §2 |
| 作业字段怎么写 | [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §2.3 |
| 路径/解释器规则 | [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §3 |
| 更新 / 换包 / 卸载 | [`RELEASES.md`](RELEASES.md) §6–§7 |
| 报错看不懂 | [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §6（F1–F12） |
| 什么绝对不能做 | [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §4 + [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md) |

### 我是管理员

| 场景 | 文档 |
|---|---|
| 开户 / 发钥 / 回收 / 分发 | [`MCP-ADMIN-RUNBOOK.md`](MCP-ADMIN-RUNBOOK.md)（§2.0 一次性邀请自助开户） |
| 自助开户（一次性邀请码，lab-enroll） | [`../lab/enroll/README.md`](../lab/enroll/README.md) |
| 站侧规则邮件桥（Agent Mail 邀请/FAQ/待办） | [`../lab/mail/README.md`](../lab/mail/README.md) |
| 工作站侧安装与运维 | [`../lab/README.md`](../lab/README.md) |
| 第二台工作站 / 重装 | [`../lab/deploy/README.md`](../lab/deploy/README.md) |
| 身份与密钥的正式协定 | [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md) |
| 打公开工具 zip / 私有组内 zip | [`../tools/build-lab-mcp.ps1`](../tools/build-lab-mcp.ps1) / [`../tools/build-group.ps1`](../tools/build-group.ps1) |
| 打 GitHub Release 资产 | [`../tools/build-release.ps1`](../tools/build-release.ps1) + [`RELEASES.md`](RELEASES.md) |
| public 前隐私审计 | [`../tools/public-privacy.ps1`](../tools/public-privacy.ps1) |
| 当前阶段做到哪、还欠什么 | [`P1-STATUS.md`](P1-STATUS.md) |
| 本机运维笔记 | 私有 `zju-ssh-group` 仓库的 `ops/`（clone 到 `../group/ops/`） |
| 网络方案为什么这么选 | [`NETWORK-ACCESS-RESEARCH.md`](NETWORK-ACCESS-RESEARCH.md) |

### 我是公开用户 / 只想用工具

| 想做什么 | 文档 |
|---|---|
| 用 `zju-ssh` 连工作站 | [`../client/README.md`](../client/README.md) |
| 发布客户端 | [`../client/RELEASE.md`](../client/RELEASE.md) |
| 把 `lab-mcp` 接到自己的 labd | [`../lab-mcp/README.md`](../lab-mcp/README.md) |
| 自建站侧 | [`../lab/README.md`](../lab/README.md) / [`../lab/deploy/README.md`](../lab/deploy/README.md) |

---

## 2. 文档权威性（单一事实源）

| 事实 | 唯一来源 |
|---|---|
| 连接环境变量、默认值、安装器参数 | [`../lab-mcp/README.md`](../lab-mcp/README.md) |
| Release 资产、group zip、成员获取与更新 | [`RELEASES.md`](RELEASES.md) |
| 组员逐步安装 | [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) |
| 3 分钟速查 | [`MCP-QUICKSTART.md`](MCP-QUICKSTART.md) |
| 工具集、作业字段、路径、故障排查 | [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) |
| 身份/密钥/破窗策略 | [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md) |
| 管理员开户/发钥/回收/分发 | [`MCP-ADMIN-RUNBOOK.md`](MCP-ADMIN-RUNBOOK.md) |
| 站侧架构与运行不变量 | [`../lab/README.md`](../lab/README.md) |
| 站侧规则邮件桥（白名单/FAQ/安全边界） | [`../lab/mail/README.md`](../lab/mail/README.md) |
| 站侧部署/第二台机器 | [`../lab/deploy/README.md`](../lab/deploy/README.md) |
| 客户端发布流程 | [`../client/RELEASE.md`](../client/RELEASE.md) |
| 私有真实值 | 私有 `zju-ssh-group` 的 `private.md` |
| 版本号 | 源码（`zju-common.psm1` / `labd/__init__.py` / `lab_mcp.py`）；根 README footer 由 `tools/doc-lint.ps1` 校验 |

发生冲突时：**代码 > 专题文档 > 教程 > 速查卡**。发现冲突先改专题文档，再同步其他处。

---

## 3. 文档地图

```text
README.md                     项目地图（先看这个）
└─ docs/INDEX.md              本页：按角色导航 + 文档分工
   ├─ 组员
   │  ├─ MCP-QUICKSTART.md           3 分钟
   │  ├─ RELEASES.md                 资产/获取/校验/更新
   │  ├─ MCP-ONBOARDING-MANUAL.md    30 分钟逐步
   │  ├─ ONBOARDING-PROMPT.md        agent 代跑
   │  └─ MCP-MEMBER-GUIDE.md         参考书（工具/字段/排错）
   ├─ 管理员
   │  ├─ MCP-ADMIN-RUNBOOK.md        开户/发钥/回收/分发
   │  ├─ MCP-IDENTITY-...AGREEMENT   身份策略
   │  ├─ P1-STATUS.md                状态快照
   │  └─ ../lab/README.md            架构
   │     └─ ../lab/deploy/README.md  部署/重装
   ├─ 公开工具
   │  ├─ ../client/README.md         客户端
   │  ├─ ../client/RELEASE.md        发布
   │  └─ ../lab-mcp/README.md        MCP 工具
   └─ 调研
      └─ NETWORK-ACCESS-RESEARCH.md  接入方案取舍
```

---

## 4. 维护约定

- **命令必须实机验证过才写**；没验证的句子显式标注「未验证」。
- **同一事实只在一处维护**；其他文档引用，不复制。版本号、端口、工具清单、
  环境变量表都属于此类。
- 文档里的期望输出如果和真实输出不一致，以真实输出为准，改文档。
- 公开文档不写真实主机/账户/路径/指纹/网段；先跑
  `tools/public-privacy.ps1`，blocker 必须为 0。
- 改文档后跑 `tools/doc-lint.ps1`；它会检查版本、校验和、过期路径、MCP JSON
  与相对链接。
- 截图会过期，而且截图里的账号/地址/路径**不会被文本审计发现**：新增截图必须先脱敏；
  旧 `images/onboarding/` 已移除，不要从历史提交里恢复。
- Git 历史也是文本审计的盲区：发布前用 `git log -S`/路径审计确认历史里没有
  私有值、私有文档和泄露截图。
- 发布前检查顺序：`public-privacy.ps1` → 截图/历史审计 → `release-gate.ps1` →
  `build-release.ps1` → GitHub Release。仓库已 public；当前文本/历史/截图均为 0。
- 历史记录（`P1-STATUS.md`、`group/ops/`）可以保留旧版本号/日期，但要标明
  「快照」；不要把历史数字当成当前值。

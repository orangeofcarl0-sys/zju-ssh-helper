# 文档索引

> 按「你是谁 / 你要干什么」找，不用按文件名猜。

## 占位符

公开文档里的 `<LAB_HOST>`、`<DATA_ROOT>`、`<DATA_ROOT_WIN>`、`<PYTHON_BASE>`、
`<CONDA_ENVS>`、`<MATLAB>`、`<user>` 是脱敏占位符。真实值只在私有
`group/config.local.json`（不入库）；`lab-mcp/install.ps1` 会生成带实际值的 MCP 配置。

## 我是组员，第一次接入

| 顺序 | 文档 | 时间 | 说明 |
|---|---|---|---|
| 1 | [`MCP-QUICKSTART.md`](MCP-QUICKSTART.md) | 3 分钟 | 先看一眼整体要做什么 |
| 2 | [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) | 30 分钟 | **照着做**，逐步 + 截图 + 每步期望输出 |
| 3 | [`ONBOARDING-PROMPT.md`](ONBOARDING-PROMPT.md) | 1 分钟 | 懒人路线：把 prompt 粘给 agent，它替你跑 |
| 4 | [`../lab-mcp/README.md`](../lab-mcp/README.md) | 2 分钟 | MCP 工具本体与安装器（纯 env，无隐私） |
| 5 | [`../group.example/README.md`](../group.example/README.md) | 2 分钟 | 私有 `zju-ssh-group` 仓库怎么 clone/领取 |
| 6 | [`P1-STATUS.md`](P1-STATUS.md) §踩坑 | 排错时 | 已踩过的坑和对应处理 |

## 我是组员，日常使用

| 需求 | 去哪 |
|---|---|
| 四个工具怎么用 | [`MCP-QUICKSTART.md`](MCP-QUICKSTART.md) §6 或 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) |
| 作业提交参数怎么写 | [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) §9 字段速查 |
| 报错看不懂 | [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) §10（F1–F7） |
| 什么绝对不能做 | [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) §11 + [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md) |

## 我是管理员

| 场景 | 文档 |
|---|---|
| 开户 / 发钥匙 / 回收 | [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) §12 |
| 身份与密钥的完整协定（含破窗、轮换、兜底管理员） | [`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md) |
| 工作站侧安装与运维 | [`../lab/README.md`](../lab/README.md) |
| 打公开工具 zip / 组内私有 zip | [`../tools/build-lab-mcp.ps1`](../tools/build-lab-mcp.ps1) / [`../tools/build-group.ps1`](../tools/build-group.ps1) |
| public 前隐私审计 | [`../tools/public-privacy.ps1`](../tools/public-privacy.ps1) |
| 当前阶段做到哪、还欠什么 | [`P1-STATUS.md`](P1-STATUS.md) |
| 本机运维笔记（工作站清单/交接） | 私有 `zju-ssh-group` 仓库的 `ops/`（clone 到 `../group/ops/`） |
| 网络方案为什么这么选 | [`NETWORK-ACCESS-RESEARCH.md`](NETWORK-ACCESS-RESEARCH.md) |

## 文档之间的关系

```
MCP-QUICKSTART.md          一页速览（先看这个判断要不要往下读）
   └─ MCP-ONBOARDING-MANUAL.md   逐步手册（正文，带截图）
        ├─ ONBOARDING-PROMPT.md  同一流程的「agent 版」
        └─ P1-STATUS.md          踩坑与阶段状态（排错时查）

MCP-MEMBER-GUIDE.md        完整叙述版（口径最全，适合当参考书，不适合照着做）
MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md   身份/密钥的正式协定（有约束力）
NETWORK-ACCESS-RESEARCH.md 接入方案的调研与取舍（决策依据）
zju-ssh-group/ops/         本机运维笔记（私有仓库，clone 到 group/ops/）
```

## 维护约定

- **命令必须实机验证过才写**；没验证的句子要显式标注「未验证」。
- 手册里的期望输出如果和真实输出不一致，以真实输出为准，改文档。
- 截图会过期：GUI 改版后重新截 `images/onboarding/`，别让读者对着旧界面找按钮。
- 同一事实只在一处维护，其他地方引用而不是复制（版本号、端口、工具清单都是）。

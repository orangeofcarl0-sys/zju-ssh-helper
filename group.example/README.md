# group.example — 组内私有信息的模板

`group/` 是**独立私有仓库** `orangeofcarl0-sys/zju-ssh-group` 的 clone：
真实工作站地址、精确隐私 denylist、主机指纹、真机运维记录都在那个仓库里。
主仓库把 `group/` 加入 `.gitignore`，只提交本目录的模板，所以主仓库在审计为 0 时
可以 public；私有值只在私有仓库/私有 zip 里流转。

> **角色不同，拿的东西不同**：
> - 管理员：完整 `group/`（config + privacy + ops）；
> - 组员：只需要 `config.local.json`（管理员私发，或 group zip 内置），不需要 ops/denylist。

---

## 1. 管理员：创建 `group/`

在仓库根目录：

```powershell
git clone https://github.com/orangeofcarl0-sys/zju-ssh-group.git group
```

没有私有仓库权限时，用模板手工创建：

```powershell
mkdir group
Copy-Item lab-mcp\config.example.json group\config.local.json
Copy-Item group.example\privacy.example.json group\privacy.local.json
```

然后填真实值。可选加 `"workspace_root": "<DATA_ROOT_WIN>"`；安装器会按
`-User` 派生每人的 `LAB_WORKSPACE`。验证：

```powershell
git check-ignore group/config.local.json group/privacy.local.json
```

两条都应命中。`group/` 不在 `git ls-files` 里，`public-privacy.ps1` 天然不会扫它。

**备份**：私有仓库本身就是备份；手工创建的 `group/` 需要自行加密备份。

---

## 2. 组员：拿到连接配置

组员不需要整个私有仓库，只需要 `config.local.json`。管理员有两种发法：

| 方式 | 管理员发什么 | 组员做什么 |
|---|---|---|
| **group zip（推荐）** | `group-<ver>.zip` + SHA256 | 解压 → `cd lab-mcp` → 安装 |
| 公开 Release + config | 公开链接 + `config.local.json` | 解压公开包 → 放 `group/` → 安装 |

### 2.1 group zip（推荐）

zip 里已经带好：

```text
lab-mcp/
group/config.local.json      ← 真实连接参数
docs/
README.txt
```

组员解压到独立目录后先看 `README.txt`，再直接安装，**不需要再要配置**：

```powershell
cd <解压目录>\lab-mcp
.\install.ps1 -User <LAB_USER>
```

```bash
cd <解压目录>/lab-mcp
bash install.sh --user <LAB_USER>
```

哈希按管理员给的 SHA256 值（或 `.sha256` 文件）核对，对不上就重新要。

### 2.2 公开 Release + 单独 config

组员从 Releases 下载完整包或 `lab-mcp-<ver>.zip`，解压后把管理员私发的
`config.local.json` 放到与 `lab-mcp/` **平级**的 `group/`：

```text
<解压目录>\
├─ lab-mcp\
└─ group\config.local.json
```

再 `cd lab-mcp` 安装。放成 `lab-mcp\group\` 会报 `config not found`。

### 2.3 边界

- 整个 `zju-ssh-group` 私有仓库只给管理员；普通组员不需要 `private.md`、
  `privacy.local.json` 或 `ops/`。
- **不要**把 `group-<ver>.zip` 发到群文件、公开渠道或共享盘——它含真实连接参数。
- 组员更新：路线 A 下载新 Release，保留旧 `group/config.local.json`；
  路线 B 向管理员要新 zip，解压到新目录，不要覆盖旧目录。

详细步骤、校验命令、安装期报错见 [`../docs/RELEASES.md`](../docs/RELEASES.md)。

---

## 3. 安装 / 更新

Windows：

```powershell
cd lab-mcp
.\install.ps1 -User <LAB_USER>
```

macOS / Linux：

```bash
cd lab-mcp
bash install.sh --user <LAB_USER>
```

安装器读取 `../group/config.local.json`，校验 `lab_mcp.py`，把工具复制到本机可写目录，
并生成 `mcp-config.json`。配置里有 `workspace_root` 时会派生 `LAB_WORKSPACE`
（个人工作区）；也可以用 `-Workspace` / `--workspace` 显式覆盖。`-Test` / `--test`
可顺手跑一次 `hello`。

更新：路线 A 下载新 Release 并保留 `group/config.local.json`；路线 B 换新
`group-<ver>.zip`。两种情况都重跑安装器；旧文件会备份成 `.bak-<时间戳>`。
成员文档见 [`../docs/MCP-ONBOARDING-MANUAL.md`](../docs/MCP-ONBOARDING-MANUAL.md)。

---

## 4. public 前

`tools/public-privacy.ps1` 扫描主仓库的跟踪文件（`group/` 天然不在其中），
用通用规则 + `group/privacy.local.json` 的精确规则检查。**改主仓库可见性前必须为 0。**

```powershell
.\tools\public-privacy.ps1
```

真实值只留在 `group/`；不要把 `config.local.json`、`privacy.local.json`、
`group/ops/` 复制进主仓库的任何目录。

# group.example — 组内私有信息的模板

`group/` 是**独立私有仓库** `orangeofcarl0-sys/zju-ssh-group` 的 clone：
真实工作站地址、精确隐私 denylist、主机指纹、真机运维记录都在那个仓库里。
主仓库把 `group/` 加入 `.gitignore`，只提交本目录的模板，所以主仓库在审计为 0 时
可以 public；私有值只在私有仓库/私有 zip 里流转。

> **角色不同，拿的东西不同**：
> - 管理员：完整 `group/`（config + privacy + ops）；
> - 组员：只需要 `config.local.json`（通过私有仓库或 group zip），不需要 ops/denylist。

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

然后填真实值。验证：

```powershell
git check-ignore group/config.local.json group/privacy.local.json
```

两条都应命中。`group/` 不在 `git ls-files` 里，`public-privacy.ps1` 天然不会扫它。

**备份**：私有仓库本身就是备份；手工创建的 `group/` 需要自行加密备份。

---

## 2. 组员：拿到连接配置

| 方式 | 组员做什么 | 管理员做什么 |
|---|---|---|
| Releases + config（推荐） | 从公开 Releases 下载完整包 / `lab-mcp-0.2.0.zip`；把管理员发的 `config.local.json` 放进 `group/` | 私下发 `config.local.json` |
| group zip | 收 `group-<ver>.zip`，解压即含 `lab-mcp/` 与 `group/config.local.json` | `tools/build-group.ps1` 打包并私下发送 |

整个 `zju-ssh-group` 私有仓库只给管理员；普通组员不需要 `private.md`、`privacy.local.json`
或 `ops/`。**不要**把 `group-<ver>.zip` 发到群文件、公开渠道或共享盘——它含真实连接参数。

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
并生成 `mcp-config.json`。`-Test` / `--test` 可顺手跑一次 `hello`。

更新：`git -C group pull`（或换新 zip）后重跑安装器；旧文件会备份成 `.bak-<时间戳>`。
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

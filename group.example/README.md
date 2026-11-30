# group.example — 组内私有信息的模板

`group/` 是**独立私有仓库** `orangeofcarl0-sys/zju-ssh-group` 的 clone：
真实工作站地址、精确隐私 denylist、真机运维记录都在那个仓库里。
主仓库把 `group/` 加入 `.gitignore`，只提交本目录的模板，所以主仓库可以 public，
私有值只在私有仓库/私有 zip 里流转。

## 1. 拿到 `group/`

在仓库根目录：

```powershell
git clone https://github.com/orangeofcarl0-sys/zju-ssh-group.git group
```

没有私有仓库权限时，向管理员索取 `config.local.json`，用模板手工创建：

```powershell
mkdir group
Copy-Item lab-mcp\config.example.json group\config.local.json
Copy-Item group.example\privacy.example.json group\privacy.local.json
```

然后填真实值。`git check-ignore group/config.local.json` 应命中。

**备份**：私有仓库本身就是备份；手工创建的 `group/` 需要自行加密备份。

## 2. 组员怎么拿

| 方式 | 组员做什么 | 管理员做什么 |
|---|---|---|
| 仓库 | clone 主仓库，再把 `zju-ssh-group` clone 到 `group/` | 给私有仓库读权限 |
| zip | 收 `group-<ver>.zip`，解压即含 `lab-mcp/` 与 `group/config.local.json` | `tools/build-group.ps1` 打包并私下发送 |

## 3. 安装 / 更新

Windows：

```powershell
cd lab-mcp
.\install.ps1 -User <你的Linux用户名>
```

macOS / Linux：

```bash
cd lab-mcp
./install.sh --user <你的Linux用户名>
```

安装器读取 `../group/config.local.json`，校验 `lab_mcp.py`，把工具复制到本机可写目录，
并生成 `mcp-config.json`（粘进 MCP 客户端后重启）。`-Test` / `--test` 可顺手跑一次 `hello`。

更新：`git -C group pull`（或换新 zip）后重跑安装器；旧文件会备份成 `.bak-<时间戳>`。

## 4. public 前

`tools/public-privacy.ps1` 扫描主仓库的跟踪文件（`group/` 天然不在其中），
用通用规则 + `group/privacy.local.json` 的精确规则检查。**改主仓库可见性前必须为 0。**

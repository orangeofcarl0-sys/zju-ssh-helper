# group.example — 组内私有信息的模板

`group/` 是**不入库**的私有目录：真实工作站地址、精确隐私 denylist、真机运维记录
都放在那里。仓库只提交本目录的模板，所以仓库未来可以 public，而组内配置仍然私下分发。

## 1. 创建本机的 `group/`

在仓库根目录：

```powershell
mkdir group
Copy-Item lab-mcp\config.example.json group\config.local.json
Copy-Item group.example\privacy.example.json group\privacy.local.json
```

然后编辑：

- `group/config.local.json`：填真实 `lab_host` / `lab_port` / `remote_client`；
- `group/privacy.local.json`：填真实 IP、机器名、内部账号的正则/字面量。

`group/` 已被 `.gitignore` 忽略；`git check-ignore group/config.local.json` 应命中。
**它不在 git 历史里，必须自行备份**（加密压缩、私有存储或密码管理器附件）。

## 2. 组员怎么拿

两种方式，内容等价：

| 方式 | 组员做什么 | 管理员做什么 |
|---|---|---|
| 仓库 | clone 本仓库（当前 private，未来 public），把私下拿到的 `config.local.json` 放进 `group/` | 私下发 `config.local.json`（一个文件） |
| zip | 收 `group-<ver>.zip`，解压即含 `lab-mcp/` 与 `group/config.local.json` | `tools/build-group.ps1` 打包并私下发送 |

仓库方式下，工具代码和文档都来自仓库；只有连接配置是私下的。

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

更新：`git pull`（或换新 zip）后重跑安装器；旧文件会备份成 `.bak-<时间戳>`。

## 4. public 前

仓库计划未来 public。`tools/public-privacy.ps1` 会扫描**跟踪文件**（`group/` 天然不在其中），
用通用规则 + `group/privacy.local.json` 的精确规则列出还需要脱敏/迁移的内容。
在审计没有清零之前，不要改变仓库可见性。

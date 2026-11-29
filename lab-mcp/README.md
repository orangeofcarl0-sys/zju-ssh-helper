# lab-mcp

工作站 `labd` 的 stdio MCP server。纯 Python 标准库，无第三方依赖；把四个工具
（`lab_workstation` / `lab_plan` / `lab_job` / `lab_usage`）暴露给 Codex、ZCode、
Claude 等 MCP 客户端。

**这个目录本身不含任何工作站地址、账户或密钥。** 连接身份全部由环境变量注入，
所以它可以作为普通公开工具分发。

---

## 依赖

- Python 3.8+（Windows 用 `py -3`，macOS/Linux 用 `python3`）
- 系统 OpenSSH 客户端（`ssh` / `ssh.exe`）
- 一个能登录工作站的 Linux 账户，以及对应的私钥
- 工作站上已安装 `labd` 与 `/opt/lab/bin/labd-client`

## 环境变量

| 变量 | 必填 | 说明 |
|---|---|---|
| `LAB_HOST` | 是 | 工作站地址 |
| `LAB_USER` | 是 | 你的 Linux 用户名 |
| `LAB_KEY` | 是 | 私钥**路径**（不是私钥内容） |
| `LAB_PORT` | 否 | SSH 端口，默认 `2222` |
| `LAB_REMOTE_CLIENT` | 否 | 远端 RPC 客户端，默认 `/opt/lab/bin/labd-client` |
| `LAB_SSH` | 否 | 自定义 ssh 可执行文件 |
| `LAB_MCP_DEBUG` | 否 | 设为文件路径时记录 JSON-RPC 帧（含路径，排错用） |

缺少必填项时，`lab_mcp.py` 会直接退出（exit 3）并提示运行安装器。

## 安装器

`install.ps1`（Windows）和 `install.sh`（macOS/Linux）会：

1. 读取连接配置（默认 `../group/config.local.json`，可用 `-Config` / `--config` 指定）；
2. 用 `SHA256SUMS.txt` 校验 `lab_mcp.py`；
3. 复制到本机可写目录并备份旧文件；
4. 生成 `mcp-config.json`（可直接粘进 MCP 客户端）；
5. 可选 `-Test` / `--test` 直接跑一次 `hello`。

### Windows

```powershell
cd lab-mcp
.\install.ps1 -User <你的Linux用户名>
```

默认把工具装到 `%LOCALAPPDATA%\lab-mcp\lab_mcp.py`，配置写到同目录
`mcp-config.json`。私钥默认 `%USERPROFILE%\.ssh\lab_ed25519`，可用 `-Key` 指定。

### macOS / Linux

```bash
cd lab-mcp
./install.sh --user <你的Linux用户名>
```

默认装到 `${XDG_DATA_HOME:-$HOME/.local/share}/lab-mcp/`。

### 没有组内配置时

公开使用时不需要 `group/`：自己写一个 JSON：

```json
{ "lab_host": "<LAB_HOST>", "lab_port": 2222, "remote_client": "/opt/lab/bin/labd-client" }
```

然后 `-Config <你的.json>` / `--config <你的.json>`。

## 手动运行 / MCP 配置

生成后的 `mcp-config.json` 形如：

```json
{
  "mcpServers": {
    "lab": {
      "command": "py",
      "args": ["-3", "C:\\Users\\<你>\\AppData\\Local\\lab-mcp\\lab_mcp.py"],
      "env": {
        "LAB_HOST": "<LAB_HOST>",
        "LAB_PORT": "2222",
        "LAB_USER": "<你的Linux用户名>",
        "LAB_KEY": "C:\\Users\\<你>\\.ssh\\lab_ed25519",
        "LAB_REMOTE_CLIENT": "/opt/lab/bin/labd-client"
      }
    }
  }
}
```

把 `mcpServers` 块合并进客户端配置，重启客户端。macOS/Linux 的 `command` 是
`python3`，`args` 只有脚本路径。

## 工具

| 工具 | 作用 |
|---|---|
| `lab_workstation` | 队列、执行器、GPU、磁盘状态 |
| `lab_plan` | 本机还是工作站执行（含 RPC `assess`） |
| `lab_job` | `submit` / `list` / `get` / `logs` / `cancel` |
| `lab_usage` | 成员/项目用量与磁盘余量 |

## 版本

`lab_mcp.py --version` 输出 JSON，例如：

```json
{"name": "lab-mcp", "version": "0.2.0"}
```

## 安全

- 私钥只在本机；`LAB_KEY` 是路径，不是内容。
- 不要把私钥、密码、生成的 `mcp-config.json` 提交到仓库。
- 安装器只从本目录复制代码；校验和不匹配会中止。
- 不要在全员可写的共享目录直接运行 MCP server（供应链风险），先复制到本机目录。

## 测试

```bash
cd lab-mcp
python -m unittest discover -s tests -v
```

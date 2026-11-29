# 工作站 MCP 快速配置卡（组员版）

> 第一次配置看这一页；完整说明见 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)。
> 目标：30 分钟内让 agent 成功调用 `lab_workstation` 并跑完一个 `print(12345)`。

## 0. 先确认

- [ ] 你有**个人**工作站 Linux 账户（不是 `publicuser`、不是 `a`）。
- [ ] 你的机器能访问 `192.0.2.10:2222`（校内/VPN）。
- [ ] Windows 有 `ssh.exe`：`ssh -V`。
- [ ] 有 Python 3.9+：`py -3 --version`。
- [ ] 你从仓库 `lab-mcp/`（或管理员发的 group zip）运行过安装器：
      `.\install.ps1 -User <你的Linux用户名>` / `./install.sh --user <你的Linux用户名>`。
- [ ] 你从管理员私下拿到了 `config.local.json`，放在仓库根 `group/`（zip 方式已内置）。

## 1. 生成专用 key（只做一次）

Windows PowerShell：

```powershell
ssh-keygen -t ed25519 -a 100 -f "$env:USERPROFILE\.ssh\lab_ed25519" -C "$env:USERNAME@$env:COMPUTERNAME"
```

Linux/macOS：

```bash
ssh-keygen -t ed25519 -a 100 -f ~/.ssh/lab_ed25519 -C "$(whoami)@$(hostname)"
```

你会得到：

- `lab_ed25519`：**私钥，永不外发**；
- `lab_ed25519.pub`：公钥，交给管理员。

## 2. 交公钥 + 核对指纹

```powershell
ssh-keygen -lf "$env:USERPROFILE\.ssh\lab_ed25519.pub"
```

把 **`.pub` 文件**发给管理员，并通过另一个渠道（当面/语音）念
`SHA256:` 后前 8 位。管理员核对后登记到你的账户。

> **口令必须留空**：MCP 固定用 `-i <key> -o BatchMode=yes -o IdentitiesOnly=yes`，
> 不弹口令、也不读 ssh-agent（Windows 的 ssh-agent 帮不上）。
> 带 passphrase 的 key 在 MCP 里会稳定认证失败——用无口令专用 key + 严格文件权限。

## 3. 先测裸 SSH（MCP 之前）

第一次连接会问 host key；先向管理员核对指纹，再输入 `yes`。

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <你的Linux用户名>@192.0.2.10 "echo LAB_OK; id"
```

期望看到 `LAB_OK` 和你的 uid。

再测 labd：

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" <你的Linux用户名>@192.0.2.10 "/opt/lab/bin/labd-client --call hello '{}'"
```

期望返回 `"ok": true` 和你的 `uid`。

**这一步不通，不要配 MCP。**

## 4. 填 MCP 配置

### ZCode

`C:\Users\<你>\.zcode\cli\config.json`：

```json
{
  "mcp": {
    "servers": {
      "lab": {
        "command": "py",
        "args": ["-3", "C:\\Users\\<你>\\AppData\\Local\\lab-mcp\\lab_mcp.py"],
        "env": {
          "LAB_HOST": "192.0.2.10",
          "LAB_PORT": "2222",
          "LAB_USER": "<你的Linux用户名>",
          "LAB_KEY": "C:\\Users\\<你>\\.ssh\\lab_ed25519",
          "LAB_REMOTE_CLIENT": "/opt/lab/bin/labd-client"
        }
      }
    }
  }
}
```

- 已有 `mcp.servers` 时**合并**，不要覆盖整个文件。
- `LAB_KEY` 是私钥**路径**，不是内容；必须是绝对路径。
- `py` 不在 PATH 时，`command` 换成 Python 绝对路径，`args` 只留脚本路径。
- 改完**重启客户端**。

### Claude Code / Codex

Claude Code 用 `.mcp.json` 的 `mcpServers.lab`；Codex 用
`~/.codex/config.toml` 的 `[mcp_servers.lab]`。

Codex 桌面版也可以图形化添加：`Ctrl+,` → 搜 `MCP` → **MCP 服务器** →
**添加 → 添加 MCP 服务器**，名称 `lab`、类型 `STDIO`、命令 `py`、参数
`-3 <lab_mcp.py 路径>`，其余环境变量同上。保存后新建对话，应出现
`mcp__lab__lab_workstation` 等工具。

> 如果 Codex 日志报 `timed out awaiting tools/list after 30s`，先确认
> `lab_mcp.py` 是 **0.2.0 或更新**（修了 Windows GBK stdout；0.2.0 起连接信息只走 env）。

完整模板见 [`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §4.5。

## 5. 验证

```powershell
@'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
'@ | py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py"
```

看到 `initialize` 和四个工具后，重启客户端，对 agent 说：

> 调用 `lab_workstation`，告诉我队列、执行器、磁盘。

再跑一个冒烟作业：

> 用 lab_plan 评估一个 60 秒的 Python 小任务；如果建议远端，就提交
> `D:\ProgramData\anaconda3\python.exe -c "print(12345)"`，cwd 用我的目录，
> timeout 60 秒，然后告诉我 job_id 和结果。

## 6. 四个工具速查

| 工具 | 用途 | 关键点 |
|---|---|---|
| `lab_workstation` | 队列/执行器/GPU/磁盘 | 提交前先看；`workers=[]` 说明执行器没连上 |
| `lab_plan` | 本机还是远端 | `placement=remote` 才提交；`local` 就在本机跑 |
| `lab_job` | 提交/查询/日志/取消 | 作业 JSON 用 Windows 路径；设置 `timeout_sec` |
| `lab_usage` | 用量/磁盘 | `scan=true` 很慢，别频繁扫 |

## 7. 最常见的 5 个错误

| 现象 | 原因 | 处理 |
|---|---|---|
| `Permission denied (publickey)` | 用户/ key 路径/ 公钥未登记 | 核对 `LAB_USER`、`LAB_KEY`；重跑 §3 |
| `Connection closed by remote host` | 服务端 sshd/WSL 异常 | 找管理员；换 key 没用 |
| 客户端看不到 `lab` 工具 | 配置语法/路径/没重启 | 跑 §5 的本地 stdio 测试 |
| `策略拒绝：cwd...` | 不在允许的根目录，或用了 Linux 路径 | 改 `D:\lab-data\<你>\...`（别人的目录只告警，不拒绝） |
| 作业立刻 failed | 脚本路径/环境/权限 | `lab_job logs` 看最后 200 行 |

## 8. 三条红线

1. **私钥不进 MCP 配置、聊天、仓库、共享盘。**
2. **不共用 key；一个设备一把，丢失立即吊销。**
3. **不把密码/token/敏感数据写进 `argv`/`env`/`cwd`。**

另外：MATLAB 仍用 `labctl run matlab`；不要用 `publicuser` 跑个人任务；
MCP 不能 sudo、不能恢复误删、不能上传本地文件。

---

完整版：[`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md)
身份/密钥协定：[`MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)

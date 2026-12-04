# 发布与获取：Release 资产与 group zip

> **受众**：第一次拿到包的组员；文末是管理员发布/打包流程。
> 公开工具从 GitHub Releases 下载；真实连接参数 `group/config.local.json`
> 只由管理员私下发，或内置在私有 `group-<ver>.zip` 里。
>
> 最新发布：<https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest>

---

## 0. 先认清手里的包

| 包名（示例） | 来源 | 里面是什么 | 还需要什么 |
|---|---|---|---|
| `zju-ssh-helper-v2026.12.02.zip` | 公开 Release | 完整源码快照：`client/` `lab-mcp/` `lab/` `docs/` `tools/` `group.example/` | `config.local.json` |
| `lab-mcp-0.6.0.zip` | 公开 Release | 只有 `lab-mcp/`（工具 + 安装器 + 测试） | `config.local.json` |
| `zju-ssh-v1.5.1-windows.zip` | 公开 Release | Windows 客户端（GUI + CLI） | 不需要 |
| `zju-ssh-v1.5.1-macos.zip` | 公开 Release | macOS / Linux 客户端（CLI） | 不需要 |
| `group-0.6.0.zip` | **管理员私发** | `lab-mcp/` + `group/config.local.json` + `docs/` + `README.txt` | 不需要 |
| `config.local.json` | **管理员私发** | 三个连接字段：`lab_host` / `lab_port` / `remote_client`；可选 `workspace_root` | — |
| `SHA256SUMS.txt` | 公开 Release | 四个公开 zip 的 SHA256 | — |

三个版本号不要混：

- `v2026.12.02` 是**发布批次日期**，每次发版递增；
- `v1.5.1` 是客户端版本，`0.6.0` 是 `lab-mcp` 版本，`0.1.0` 是站侧 `labd` 版本；
- `releases/latest` 永远指向最新批次，不用记日期。

`group-<ver>.zip` 里的 `<ver>` 是 **lab-mcp 版本**（当前 `0.6.0`），不是日期。
安装器至少需要 `group/config.local.json` 里的三个连接字段；可选
`workspace_root` 用来派生个人工作区。

> **0.6.0 的工具变化**：`lab_exec` 新增 `win_argv`，可以用 `labrunner` 非管理员
> 身份运行 `cmd.exe`/`powershell.exe`/便携 CLI；仍无管理员、无 GUI/UAC。
> 0.5.0 的直连默认开启、`lab_shell`、`Host lab` 保持不变。连接配置不用改；
> 重跑安装器、重启客户端即可。要回到纯 labd 模式，设 `LAB_DISABLE_SSH=1`。
> `lab_exec` 的 `code` 模式需要站侧 `labd` 提供 `status.python_base`；旧 `labd`
> 请在成员配置里设 `LAB_PYTHON=<PYTHON_BASE>`，或升级站侧。

---

## 1. 选一条路线

| 你的情况 | 走哪条 | 耗时 |
|---|---|---|
| 管理员已经发了 `group-<ver>.zip` | **路线 B**（最省事） | 5 分钟 |
| 只有公开下载地址，管理员另发 `config.local.json` | **路线 A** | 10 分钟 |
| 只要 `zju-ssh` 客户端，不用 MCP | **路线 C** | 3 分钟 |
| 想看源码 / 自己构建 / 当管理员 | 下载完整包，按 `lab/README.md` 部署 | — |

两条 MCP 路线最后都落在同一个安装器上，区别只有两点：

1. `config.local.json` 是**自己放进 `group/`**，还是 **zip 里已经带好**；
2. group zip 额外带了成员文档，但不含 `tests/`。

**不要 clone 仓库**：Release 里的完整包就是源码快照；只有开发/贡献者才需要 clone。

---

## 2. 路线 A：公开 Release + `config.local.json`

### 2.1 下载

打开 <https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest>，二选一：

| 下载 | 适用 | 解压后 |
|---|---|---|
| `zju-ssh-helper-v<日期>.zip` | 想同时有文档、客户端源码、站侧代码 | 一个 `zju-ssh-helper-v<日期>/` 目录 |
| `lab-mcp-<ver>.zip` | 只要 MCP 工具，包更小 | 一个 `lab-mcp/` 目录 |

同时下载 `SHA256SUMS.txt`（校验用，很小）。

> 不要用 GitHub 页面底部自动生成的 “Source code (zip)”——它不在
> `SHA256SUMS.txt` 里，内容也随打包方式变化。用 Release 里上传的资产。

### 2.2 解压到独立目录

选一个**本地个人目录**，例如 `C:\Users\<你>\lab`。不要放在：

- 全员可写的共享盘 / `<DATA_ROOT_WIN>\Public`；
- OneDrive、iCloud、坚果云等自动同步目录（`group/` 里有内部地址）；
- `C:\Program Files`（安装器不需要管理员权限，也不该往那里写）。

Windows PowerShell：

```powershell
$root = "$env:USERPROFILE\lab"
New-Item -ItemType Directory -Force $root | Out-Null
Expand-Archive -Path "$env:USERPROFILE\Downloads\zju-ssh-helper-v2026.12.02.zip" -DestinationPath $root
Get-ChildItem $root
```

```bash
# macOS / Linux
mkdir -p ~/lab
unzip ~/Downloads/zju-ssh-helper-v2026.12.02.zip -d ~/lab
ls ~/lab
```

用资源管理器“全部解压缩”也可以。解压后先确认**只有一层**目录：

```text
C:\Users\<你>\lab\
└─ zju-ssh-helper-v2026.12.02\
   ├─ lab-mcp\          ← 安装器在这里
   ├─ docs\
   ├─ client\
   ├─ lab\
   ├─ tools\
   ├─ group.example\
   └─ README.md
```

如果看到 `zju-ssh-helper-v2026.12.02\zju-ssh-helper-v2026.12.02\...`，说明多套了一层；
把内层目录整体移到上一层再继续。

### 2.3 放 `config.local.json`

`group/` 必须和 `lab-mcp/` **平级**，不是放在 `lab-mcp/` 里面：

```text
zju-ssh-helper-v2026.12.02\
├─ lab-mcp\
│  ├─ install.ps1
│  ├─ install.sh
│  ├─ lab_mcp.py
│  └─ SHA256SUMS.txt
└─ group\                 ← 新建
   └─ config.local.json
```

Windows：

```powershell
cd "$env:USERPROFILE\lab\zju-ssh-helper-v2026.12.02"
New-Item -ItemType Directory -Force .\group | Out-Null
Copy-Item "<管理员发给你的路径>\config.local.json" .\group\config.local.json
```

macOS / Linux：

```bash
cd ~/lab/zju-ssh-helper-v2026.12.02
mkdir -p group
cp "<config.local.json 路径>" group/config.local.json
```

确认文件能解析（不打印主机地址）：

```powershell
try {
  Get-Content .\group\config.local.json -Raw | ConvertFrom-Json | Out-Null
  'CONFIG_OK'
} catch { 'CONFIG_BAD' }
```

```bash
python3 -c 'import json; json.load(open("group/config.local.json")); print("CONFIG_OK")'
```

期望 `CONFIG_OK`。若报错，见 §8 F1–F3。
配置里可能有可选的 `workspace_root`；安装器会据此派生个人工作区
`LAB_WORKSPACE`。没有这个键也能安装，只是作业必须显式给 `cwd`。

### 2.4 校验下载完整性

Windows：

```powershell
Get-FileHash .\zju-ssh-helper-v2026.12.02.zip -Algorithm SHA256
# 或：certutil -hashfile .\zju-ssh-helper-v2026.12.02.zip SHA256
```

macOS / Linux（只校验你下载的那一个文件）：

```bash
grep 'zju-ssh-helper-v2026.12.02.zip' SHA256SUMS.txt
shasum -a 256 zju-ssh-helper-v2026.12.02.zip
```

两行哈希必须一致（大小写不敏感）。

> `shasum -c SHA256SUMS.txt` 会检查表里的**全部** zip；你只下了一个文件时会报
> “No such file”。要么把四个 zip 都下齐，要么像上面这样只比对一行。

### 2.5 安装

Windows（在 `lab-mcp/` 目录）：

```powershell
cd "$env:USERPROFILE\lab\zju-ssh-helper-v2026.12.02\lab-mcp"
.\install.ps1 -User <LAB_USER>
```

如果提示“无法加载文件……因为在此系统上禁止运行脚本”，用这一条绕过（只对本次进程生效）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -User <LAB_USER>
```

macOS / Linux：

```bash
cd ~/lab/zju-ssh-helper-v2026.12.02/lab-mcp
bash install.sh --user <LAB_USER>
```

> 用 `bash install.sh` 而不是 `./install.sh`：zip 在 Windows 上打包会丢 Unix
> 执行位，直接 `./` 会报 `Permission denied`。

期望输出（路径因平台而异）：

```text
[i] installed C:\Users\<你>\AppData\Local\lab-mcp\lab_mcp.py
[i] generated C:\Users\<你>\AppData\Local\lab-mcp\mcp-config.json

Add this mcpServers block to your MCP client config, then restart the client:
{ ... "mcpServers": { "lab": { ... } } ... }
```

安装器同时检查了四件事：`config.local.json` 存在且不是模板、`lab_mcp.py` 的
SHA256 与 `SHA256SUMS.txt` 一致、系统里有 Python 3；配置带 `workspace_root` 时会
派生并校验 `LAB_WORKSPACE`（必须是 Windows 绝对路径）。

私钥不存在时只警告、不中止——它只把**路径**写进配置，不读私钥内容。
密钥、公钥登记、`known_hosts` 和首次连通性验证按
[`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) §2–§5 做；都通过后，
再把 §2.6 的配置合并进客户端并重启。

### 2.6 合并进 MCP 客户端

安装器**不会**改你的客户端配置，只生成 `mcp-config.json`。把其中的
`mcpServers` 块合并进对应文件，然后**重启客户端**：

| 客户端 | 配置文件 | 顶层键 |
|---|---|---|
| Codex | `%USERPROFILE%\.codex\config.toml` | `[mcp_servers.lab]` |
| ZCode | `%USERPROFILE%\.zcode\cli\config.json` | `mcp.servers.lab` |
| Claude Code | 项目根 `.mcp.json` | `mcpServers.lab` |

合并规则：只加 `lab` 这一项，不要整文件覆盖；`LAB_KEY` 是路径不是私钥内容；
JSON 里的反斜杠写两个。完整模板见
[`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) 附录 D。

装完先验版本：

```powershell
py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" --version
# {"name": "lab-mcp", "version": "0.6.0"}
```

```bash
python3 "${XDG_DATA_HOME:-$HOME/.local/share}/lab-mcp/lab_mcp.py" --version
```

低于 `0.6.0` 说明用的是旧包，回 §2.1 重新下载。

---

## 3. 路线 B：管理员发的 `group-<ver>.zip`

### 3.1 你会收到什么

管理员通过私聊/私有存储发来一个 `group-0.6.0.zip`（版本号随 `lab-mcp` 变），
可能同时给一个 SHA256 值或 `group-0.6.0.zip.sha256` 文件。

这个包**已经内置真实连接配置**，所以：

- 不需要再向管理员要 `config.local.json`；
- 不需要自己建 `group/`；
- **不要**转发、上传、放进群文件/共享盘/公开仓库。

### 3.2 解压后的目录

解压到独立目录：Windows 用资源管理器或 `Expand-Archive`；macOS / Linux 用
`unzip group-0.6.0.zip -d <目录>`。应看到：

```text
<解压目录>\
├─ README.txt
├─ lab-mcp\
│  ├─ install.ps1
│  ├─ install.sh
│  ├─ lab_mcp.py
│  ├─ SHA256SUMS.txt
│  ├─ config.example.json
│  └─ README.md
├─ group\
│  └─ config.local.json      ← 真实连接参数，已内置
└─ docs\
   ├─ MCP-QUICKSTART.md
   ├─ RELEASES.md
   ├─ MCP-ONBOARDING-MANUAL.md
   ├─ MCP-MEMBER-GUIDE.md
   ├─ ONBOARDING-PROMPT.md
   ├─ MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md
   └─ P1-STATUS.md
```

注意两点：

1. `group/` 和 `lab-mcp/` 平级，安装器默认就找 `../group/config.local.json`；
2. group zip 不含 `lab-mcp/tests/`（公开的 `lab-mcp-<ver>.zip` 才含），
   组员不需要跑单测。

`README.txt` 是同样的三步速查（解压 → `cd lab-mcp` → 安装）；`docs/` 是成员文档副本，
不用再单独下载。

### 3.3 校验

```powershell
Get-FileHash .\group-0.6.0.zip -Algorithm SHA256
```

```bash
shasum -a 256 group-0.6.0.zip
```

与管理员给的哈希比对。对不上就停下来重新要一份，不要解压使用。

### 3.4 安装

```powershell
cd <解压目录>\lab-mcp
.\install.ps1 -User <LAB_USER>
```

```bash
cd <解压目录>/lab-mcp
bash install.sh --user <LAB_USER>
```

没有“放配置”这一步。group zip 的配置里带 `workspace_root` 时，安装器会自动
派生 `LAB_WORKSPACE`；不需要手写工作区路径。安装器输出、默认路径、备份行为
与路线 A 完全相同（见 §5）。之后同样把 `mcp-config.json` 合并进客户端并重启。

### 3.5 路线 A 与 B 对照

| 项 | 路线 A（公开包 + config） | 路线 B（group zip） |
|---|---|---|
| 工具来源 | GitHub Releases | 管理员私发 |
| 连接配置 | 自己放进 `group/` | 已内置 |
| 成员文档 | 完整包含在完整包里 | 已内置 7 篇 |
| `tests/` | `lab-mcp-<ver>.zip` 含 | 不含 |
| 包能否公开 | 可以 | **不可以** |
| 更新方式 | 下新 Release，保留旧 `group/config.local.json` | 向管理员要新 zip，解压到新目录 |

---

## 4. 路线 C：只要客户端

`zju-ssh-v1.5.1-windows.zip` / `-macos.zip` 的 zip **根目录就是文件**，没有外层
文件夹。所以先建一个专用目录再解压，否则文件会散在当前目录：

```text
zju-ssh-v1.5.1-windows\
├─ Start-GUI.bat
├─ zju-ssh.ps1
├─ zju-ssh-gui.ps1
├─ zju-common.psm1
├─ zju-runner.ps1
├─ sshpipe.cs
├─ config.example.json
├─ README.md
├─ LICENSE
└─ monitor\ssh-log.ps1
```

Windows：双击 `Start-GUI.bat`，或

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\zju-ssh.ps1
```

macOS / Linux：

```bash
bash zju-ssh.sh
```

客户端**不需要** `group/` 配置：工作站地址和账户在客户端自己的设置里填，
首次校外连接会拉起 zju-connect 隧道。详见 [`../client/README.md`](../client/README.md)。

---

## 5. 安装器到底做了什么（两条路线共用）

| 项 | Windows | macOS / Linux |
|---|---|---|
| 默认配置 | `..\group\config.local.json` | `../group/config.local.json` |
| 默认私钥 | `%USERPROFILE%\.ssh\lab_ed25519` | `~/.ssh/lab_ed25519` |
| 工作区 | `workspace_root` + `-User` 派生；`-Workspace` 覆盖 | 同左（用 `--workspace`） |
| 安装目录 | `%LOCALAPPDATA%\lab-mcp\` | `${XDG_DATA_HOME:-~/.local/share}/lab-mcp/` |
| 生成文件 | `lab_mcp.py`、`mcp-config.json` | 同左 |
| Python 命令 | `py -3`，没有则 `python` | `python3` |
| 旧文件备份 | `*.bak-yyyyMMdd-HHmmss` | 同左 |

安装器会做：

1. 读取配置，检查 `lab_host` / `lab_port` / `remote_client` 三个键，拒绝 `<...>` 占位符；
   有 `workspace_root` 时派生 `LAB_WORKSPACE` 并校验为 Windows 绝对路径；
2. 用 `SHA256SUMS.txt` 校验 `lab_mcp.py`；
3. 复制工具到本机可写目录（覆盖前先备份）；
4. 生成 `mcp-config.json`，打印出来供你合并；
5. 在 `~/.ssh/config` 写入/更新 `Host lab` 托管块（`-SshHost` / `--ssh-host`
   可改名，`-NoSshConfig` / `--no-ssh-config` 可跳过）；已有未托管的同名
   Host 会中止，不会覆盖。

安装器**不会**做：

- 改你的 MCP 客户端配置（只生成文件）；
- 生成/复制私钥；
- 创建/删除工作区目录（只写 `LAB_WORKSPACE` 路径）；
- 写 `known_hosts`（`-Test` 之前要先手动接受主机指纹）；
- 安装 Python、ssh 或 zju-connect。

可选参数：

```powershell
.\install.ps1 -User <LAB_USER> -Workspace "<DATA_ROOT_WIN>\<LAB_USER>" `
  -Key <私钥路径> -Config <配置路径> -Dest <目录> -Test -DryRun
```

`-DryRun` 只打印将写入的配置，不落盘；`-Test` 安装后直接跑一次
`labd-client --call hello '{}'`，失败会非零退出。首次使用建议先 `-DryRun`
确认路径，再正式安装。

---

## 6. 更新

### 路线 A

1. 下载新批次的完整包或 `lab-mcp-<新版本>.zip`，解压到**新目录**；
2. 把旧的 `group/config.local.json` 复制到新目录的 `group/`（或整个 `group/` 目录复制过去）；
3. `cd <新目录>\lab-mcp`，重跑 `install.ps1 -User <LAB_USER>`；
4. 重启客户端；
5. 验证版本：`py -3 "$env:LOCALAPPDATA\lab-mcp\lab_mcp.py" --version`。

### 路线 B

1. 向管理员要新的 `group-<ver>.zip`；
2. 解压到新目录（不要覆盖旧目录，避免新旧文件混在一起）；
3. `cd <新目录>\lab-mcp`，重跑安装器；
4. 重启客户端。

### 通用规则

- **不要**手工编辑 `lab_mcp.py`；校验和会立刻不匹配，安装器会拒绝；
- **不要**把新包解压覆盖到旧目录上；安装器会备份 `lab_mcp.py` 和
  `mcp-config.json`，但旧目录里的其他文件不会自动清理；
- 旧备份 `.bak-*` 确认新版本可用后可以删除；
- 客户端更新是另一条线：下载新的 `zju-ssh-v<ver>-*.zip`，解压到新目录替换旧目录即可。

---

## 7. 卸载 / 回滚

1. 从客户端配置里删掉 `lab` 这一项（改前先备份）；
2. 删除安装目录：
   - Windows：`%LOCALAPPDATA%\lab-mcp\`
   - macOS / Linux：`${XDG_DATA_HOME:-~/.local/share}/lab-mcp/`
3. 删除解压出来的工具目录（group zip 里含真实配置，不用了就删）；
4. 私钥是否删除由你决定；如果这台设备不再使用，通知管理员**吊销公钥**；
5. 想回滚到上一个版本：把 `lab_mcp.py.bak-<时间戳>` 改回 `lab_mcp.py`，重启客户端。

---

## 8. 分发/安装阶段常见问题

先按错误原文对号入座；连不上工作站、`Permission denied (publickey)` 等
**连接类**问题见 [`MCP-ONBOARDING-MANUAL.md`](MCP-ONBOARDING-MANUAL.md) §10 和
[`MCP-MEMBER-GUIDE.md`](MCP-MEMBER-GUIDE.md) §6。

### F1 `config not found: ...\group\config.local.json`

目录层级不对。安装器只认 `lab-mcp/` 的**上一级** `group/`：

```text
正确：<root>\lab-mcp\install.ps1
      <root>\group\config.local.json

错误：<root>\lab-mcp\group\config.local.json
错误：<root>\group\config.local.json 与 lab-mcp 不在同一层
```

也可以不改目录，用 `-Config <路径>` / `--config <路径>` 直接指过去。

### F2 `config still has a placeholder lab_host: <LAB_HOST>`

管理员发的是模板 `config.example.json`，不是真实配置。向管理员要
`config.local.json`；不要自己猜地址。

### F3 `config is not valid JSON`

文件被聊天工具转成了纯文本、被 Word 改过，或复制时截断。重新保存/重新要一份，
确保是 UTF-8 的 JSON，键名带双引号。

### F4 `lab_mcp.py checksum mismatch`

下载不完整或被手工改过。重新下载 zip；不要改 `SHA256SUMS.txt` 来“修好”它。

### F5 `无法加载文件 ... 因为在此系统上禁止运行脚本`

PowerShell 执行策略。用：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -User <LAB_USER>
```

### F6 `bash: ./install.sh: Permission denied`

zip 丢了执行位。改用 `bash install.sh --user <LAB_USER>`，或
`chmod +x install.sh` 后再跑。

### F7 `-Test failed (exit 255)` / `Host key verification failed`

`-Test` 用 `BatchMode=yes`，不会弹“是否信任主机”。先按手册 §4 核对指纹并
`accept-new` 写入 `known_hosts`，再重跑。私钥路径不对也会失败，用 `-Key` 指定。

### F8 客户端里看不到 `lab` 工具

1. 先跑 `py -3 <安装路径>\lab_mcp.py --version`，确认 ≥ `0.6.0`；
2. 确认 `mcp-config.json` 的 `args` 指向真实存在的文件，`env` 里有
   `LAB_WORKSPACE`（如果配置了工作区）；
3. 确认改的是客户端实际读取的那个配置文件；
4. **重启客户端**（不是新开一个对话）；
5. 仍不行，按手册 §7 用 stdio 直接测 `tools/list`。

### F9 解压出双层目录

资源管理器“解压到”有时会再套一层。看到
`zju-ssh-helper-v2026.12.02\zju-ssh-helper-v2026.12.02\` 就把内层整体上移。
客户端 zip 没有外层目录，解压前先建好专用文件夹。

### F10 `Python 3 not found in PATH`

Windows 装 Python 3.9+ 并勾选 “Add python.exe to PATH”，或用 `py -3`；
macOS/Linux 确认 `python3 --version` 可用。

### F11 `job.cwd 缺失，且未配置 LAB_WORKSPACE`

MCP 0.6.0 的本地保护：没有工作区时不会替你猜路径。二选一：

1. 重跑安装器，让配置里的 `workspace_root` 派生 `LAB_WORKSPACE`；
2. 提交时显式传 `job.cwd`（工作站 Windows 绝对路径）。

---

## 9. 安全边界（组员版）

- **私钥永远不离开你的电脑**；配置里只有路径，没有私钥内容。
- `group/config.local.json` 含内部地址，**不要**提交到任何仓库、贴进公开聊天、
  发到群文件或共享盘。
- `group-<ver>.zip` 是私有包：只从管理员处接收，不转发；不用了就删除。
- 截图发群前先遮住主机地址、用户名、本地路径。
- 安装器只从当前 `lab-mcp/` 目录复制代码，并用 `SHA256SUMS.txt` 校验；
  不要从聊天窗口复制来历不明的 `lab_mcp.py` 直接运行。

---

## 10. 维护者：发布公开资产

```powershell
# 1. 在干净的工作树上构建（会先跑 public-privacy）
.\tools\build-release.ps1 -Version 2026.12.02

# 2. 打 tag 并推送
git tag -a v2026.12.02 -m "zju-ssh-helper v2026.12.02"
git push origin v2026.12.02

# 3. 创建 GitHub Release 并上传资产
gh release create v2026.12.02 `
  --title "zju-ssh-helper v2026.12.02" `
  --notes-file .\dist\release\v2026.12.02\RELEASE-NOTES.md `
  .\dist\release\v2026.12.02\*.zip `
  .\dist\release\v2026.12.02\SHA256SUMS.txt
```

发布前必须确认：

- `tools/public-privacy.ps1` 为 0；
- 完整包不含 `group/`、密钥、真实账号/路径（`git archive` 天然不含 gitignored 文件）；
- 四个 zip 与 `SHA256SUMS.txt` 一致；
- Release 里**不附加** `group-<ver>.zip`（私有包只走私聊/私有存储）。

---

## 11. 维护者：打并发送 group zip

```powershell
# 需要 group/config.local.json 已存在且填了真实值
.\tools\build-group.ps1
# 产物：dist\group-0.6.0.zip + dist\group-0.6.0.zip.sha256
```

发送时：

1. 用私聊/私有存储发 zip，**不要**发到群文件或公开链接；
2. 同时把 `sha256` 值（或 `.sha256` 文件）发给对方，让他按 §3.3 校验；
3. 告知对方解压后直接 `cd lab-mcp` 安装，不需要再要配置；
4. 换了工作站地址/端口后，重新打 zip 并通知组员更新；旧 zip 作废。

`build-group.ps1` 会先校验 `lab_mcp.py` 的 SHA256 与 `SHA256SUMS.txt` 一致，
避免把被改过的工具和真实配置打进同一个包。

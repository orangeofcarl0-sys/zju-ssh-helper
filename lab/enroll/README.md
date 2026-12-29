# lab-enroll — 一次性邀请自助开户

> **位置**：`lab/enroll/`、`lab/bin/lab-enroll-admin`、`lab/deploy/install-enroll.sh`、`lab/deploy/lab-enroll.service`
> **状态**：2026-12-29 实现并通过单元/集成测试；未在站机部署前不生效。
> **语义**：自由、自动、最少约束与最少人员介入 —— 管理员只签一次邀请码，后面的建号、写钥匙、工作区准备、发包全部自动完成，不设人工审批工单。

## 1. 它解决什么

原来的手工开户需要 4–5 轮往返（申请 → 发信息/包 → 收公钥 → 核对指纹 → 回传验证）。
`lab-enroll` 把它压成：

```text
管理员签一次性邀请码（姓名 + 学号/工号 + 预分配用户名，绑定在一起）
   │  私聊发：邀请码、登记地址、TLS 证书指纹、运行命令
   ▼
成员在本机运行 lab_enroll.py
   │  生成/确认 ~/.ssh/lab_ed25519 → 提交姓名/学号/设备名/公钥
   ▼
工作站 lab-enroll 服务（WSL systemd，root）
   │  校验邀请码/身份/TLS 指纹 → 建号或沿用已有账户（无 sudo）
   │  → 确保工作区 → 写 authorized_keys → 记录审计
   │  → 返回用户名、工作区、主机指纹、一次性包下载链接
   ▼
成员本机自动：下载 group-*.zip → 校验 SHA256 → 解压到 lab-enroll-<用户名>/
              → 写入已核实的工作站 known_hosts → 打印下一步
   ▼
成员：cd lab-mcp && .\install.ps1 -User <用户名> -Test
```

管理员只在成员申请时签发一次邀请码；不需要逐个核对验证输出或单独约时间核对主机指纹
（主机公钥随 TLS 钉住的响应一起下发，并写入 `known_hosts`）。

## 2. 服务端组成

| 文件 | 作用 |
|---|---|
| `config.py` | `/etc/lab/enroll.json` 配置 |
| `store.py` | SQLite 邀请/登记记录 + `audit.jsonl` 审计（邀请码只存哈希） |
| `keys.py` | 公钥校验、OpenSSH SHA256 指纹、主机公钥解析 |
| `provision.py` | 账户/工作区/`authorized_keys` 准备（无 shell，argv 列表） |
| `server.py` | HTTPS 服务：`POST /api/enroll`、`GET /api/package/<token>` |
| `admin.py` / `__main__.py` | 管理员 CLI：`invite` / `list` / `revoke` / `status` / `serve` |
| `lab_enroll.py` | 成员侧单文件客户端（stdlib only，可单独下载） |
| `../deploy/install-enroll.sh` | WSL 安装器（代码、配置、自签 TLS 证书、systemd） |
| `../deploy/lab-enroll.service` | systemd 单元 |
| `../windows/install-enroll-firewall.ps1` | 管理员 PowerShell：放行入站端口（来源地址复制自现有 SSH 2222 规则） |
| `../bin/lab-enroll-admin` | CLI 入口（安装到 `/opt/lab/bin`） |

## 3. 首次部署（WSL + Windows 防火墙各一次）

在 WSL 里以 root 运行（仓库可先 `scp` 到站机，或在站机已有仓库目录执行）：

```bash
sudo bash lab/deploy/install-enroll.sh \
  --package /path/to/group-0.6.1.zip \
  --lab-host '<LAB_HOST>' \
  --workspace-linux '<DATA_ROOT>' \
  --workspace-windows '<DATA_ROOT_WIN>'
```

- 首次会写 `/etc/lab/enroll.json`、创建 `/var/lib/lab/enroll/`、生成自签 TLS 证书
  `/etc/lab/enroll/tls/{cert,key}.pem`，并把组内包复制到 `/opt/lab/enroll/`。
- 脚本最后打印 **TLS 证书指纹**（`SHA256:<64 位十六进制>`）。这就是邀请消息里的
  “TLS 证书指纹”；重新生成证书（`--regen-tls`）后旧邀请全部失效。
- 更新组内包：重新运行 `install-enroll.sh --package <新 zip>`（复用已有配置与证书）。
- 需要 `python3` ≥ 3.9、`openssl`、`useradd/usermod`、`labmembers` 组（无 sudo）。

在 Windows 管理员 PowerShell 放行端口（默认 TCP 8787）：

```powershell
.\lab\windows\install-enroll-firewall.ps1
# 先预览： -Plan       参考端口不同： -ReferencePort <端口>
```

脚本从本机已有、限制来源的入站允许规则（默认查 TCP 2222 的 SSH 规则）复制
`RemoteAddress` 到新规则 `ZJU-WSL-ENROLL-8787`，不会写死校园网网段或规则名。放行后用另一台机器验证端口可达（见 §6）。

## 4. 管理员：签发、查看、撤销邀请

```bash
sudo /opt/lab/bin/lab-enroll-admin invite \
  --name '<姓名>' --student-id '<学号或工号>' --user '<Linux 用户名>' \
  [--note '<备注>'] [--ttl-hours 72] [--json]
```

输出包含邀请码、登记地址、TLS 证书指纹，以及可直接私发给成员的运行命令。
把命令和（或）`lab_enroll.py` 私发成员即可；**邀请码等同于一次性开户凭证，只走私聊**。
成员需要 Python 3.9+ 和 OpenSSH（`ssh-keygen`）；脚本也可从公开 Release 完整包的
`lab/enroll/lab_enroll.py` 获取，或直接访问仓库：
`https://raw.githubusercontent.com/orangeofcarl0-sys/zju-ssh-helper/main/lab/enroll/lab_enroll.py`

其他管理命令：

```bash
sudo /opt/lab/bin/lab-enroll-admin list                # 邀请 + 已登记成员（含指纹/设备）
sudo /opt/lab/bin/lab-enroll-admin revoke --id <ID>    # 撤销未使用的邀请
sudo /opt/lab/bin/lab-enroll-admin revoke --code <邀请码>
sudo /opt/lab/bin/lab-enroll-admin status              # 配置、证书指纹、包、主机公钥、计数
sudo /opt/lab/bin/lab-enroll-admin cert-fingerprint
```

状态与审计（都在 `/var/lib/lab/enroll/`，只给 root 读）：

- `enroll.sqlite3`：邀请、登记成员（用户名/姓名/学号/设备/公钥指纹/时间）、包下载令牌
- `audit.jsonl`：`enroll.success` / `enroll.denied` / `package.downloaded` 等事件（不含邀请码）
- 签发后把成员与指纹补记到私有 `group/ops/LAB-WORKSTATION.md`（与手工流程同一份记录）。

## 5. 成员侧流程

管理员私发的消息形如：

```text
TLS 证书指纹：SHA256:<64 位十六进制>
python lab_enroll.py --server https://<LAB_HOST>:8787 --tls-fingerprint SHA256:<...> \
    --code XXXX-XXXX-XXXX-XXXX --name "<姓名>" --student-id <学号>
```

脚本行为：

1. 检查 `~/.ssh/lab_ed25519` 与 `.pub`：都有就用；都没有会询问是否生成（`--yes` 自动生成，
   空口令，ed25519）；**只缺一个文件就停止**，让成员找管理员；已有其他密钥的，用 `--key <路径>`。
2. 用管理员给的 TLS 证书指纹钉住 HTTPS 连接；指纹不符立即中止，不发送邀请码。
3. 提交姓名/学号/工号/设备名（默认本机主机名）/公钥；服务端校验邀请码有效、信息匹配、
   公钥格式、跨成员不重复。
4. 自动建号（或沿用已存在的无 sudo 账户）、把公钥以
   `no-agent-forwarding,no-X11-forwarding` 写入 `authorized_keys`、确保个人工作区。
5. 下载 `group-*.zip`（一次性令牌），校验 SHA256，解压到 `./lab-enroll-<用户名>/`。
6. 把服务端返回的主机 ed25519 公钥写入本机 `~/.ssh/known_hosts`（已有同一主机但不同
   公钥时报错停止，不覆盖）。
7. 打印用户名、个人工作区（Windows/WSL）、主机指纹、下一步安装命令：
   `cd lab-enroll-<用户名>/lab-mcp && .\install.ps1 -User <用户名> -Test`（macOS/Linux 用 `install.sh --user <用户名> --test`）。

之后按手册第 10–15 页配置 Codex / Antigravity 即可；成员无需再回传两条验证输出
（服务端 `auth.log`、`labd` 审计与 `audit.jsonl` 都有记录）。

## 6. 验收与排障

- 站机：`systemctl status lab-enroll`；`ss -ltnp | grep 8787`；
  `sudo /opt/lab/bin/lab-enroll-admin status`。
- 从另一台可访问站机的机器：`curl -k https://<LAB_HOST>:8787/` 应返回 404 JSON
  （TLS 通即可）；正式客户端会校验证书指纹，不用 `-k`。
- 本机自测（不建账户）：`cd lab && python -m unittest tests.test_enroll -v`，覆盖公钥校验、
  邀请生命周期、提供的伪账户后端、TLS 钉扎、包校验与解压、known_hosts 冲突等。
- 常见失败：
  - `TLS 证书指纹不匹配`：核对管理员给的指纹与 `lab-enroll-admin status` 的 `tls_fingerprint`。
  - `邀请码无效、已过期或已使用`：重新签发；过期的可以 `list` 查看。
  - `公钥已登记到其他成员账户`：一人一钥，重新生成本人的密钥。
  - `账户属于管理员权限组` / `保留名`：用户名选错或该账户有 sudo，管理员人工处理。
  - 成员连接超时：先查 Windows 防火墙规则/来源地址，再查服务是否 listenting。

## 7. 回滚

```bash
sudo systemctl disable --now lab-enroll
sudo rm -f /etc/systemd/system/lab-enroll.service
sudo systemctl daemon-reload
# 可选：删除 /opt/lab/lib/enroll /opt/lab/bin/lab-enroll-admin /etc/lab/enroll /var/lib/lab/enroll
# Windows：.\lab\windows\install-enroll-firewall.ps1 -Remove
```

手工开户流程（`docs/MCP-ADMIN-RUNBOOK.md` §2.1–§2.8）保持不变，作为兜底。

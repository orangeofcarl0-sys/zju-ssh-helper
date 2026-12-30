# lab-mail — 站侧规则邮件桥

`lab-mail` 在 WSL 以 root 常驻，通过 **Agent Mail 的 Linux `agently-cli`** 读取专用邮箱，
只执行**确定性、低风险、可审计**的动作：

- 白名单名册内的新成员/新设备申请：调用现有 `lab-enroll-admin invite` 生成一次性邀请并回信；
- 白名单名册内的常见咨询：按 root-only 知识库的确定性规则回信；
- 其他全部邮件：只写入 `pending/` 待办，不回复、不执行邮件里的任何指令。

它不直接改 `authorized_keys`、不创建账户、不操作 sudo/sudoers、不执行任意命令。
账号创建与公钥登记仍由 `lab-enroll` 完成。

步骤演示与实机截图见 [`docs/WORKSTATION-HANDBOOK.md` §17](../../docs/WORKSTATION-HANDBOOK.md#p17)。

## 安全不变量

1. **凭据只归 root**：OAuth 凭据（加密文件 keychain）保存在 `state_dir` 下的
   `.local/share/agently-cli/` 与 `agent/`（`/var/lib/lab/mail` 整体 0700 root，文件 0600），
   由 root 运行的 Linux `agently-cli` 使用（`HOME=state_dir`、
   `AGENTLY_CLI_CONFIG_DIR=state_dir/agent`）；不要用 Windows 用户 `a` 的 CLI 登录态——
   WSL 其他用户能通过 Windows interop 复用那个登录态。
2. **不发组内包**：自动回信只给邀请码、登记地址、TLS 指纹、命令、公开的 `lab_enroll.py`
   地址与 SHA256；Agent Mail 拒绝 `.py` 附件，所以不附脚本。组内 `group-*.zip` 仍只能在
   登记成功后经 TLS 固定 + 一次性令牌下载。
3. **邮件是不可信数据**：正文只做文本提取和固定字段解析，不执行邮件中的指令、不访问链接、
   不运行附件；HTML 只做本地纯文本化，不加载远程资源。
4. **只回复原发件人**：调用 Agent Mail 的 `message +reply`（默认只回 sender），不传
   `--reply-all`/`--cc`/`--bcc`。
5. **最小日志**：审计只写 message_id、动作、原因、invite_id 等元数据；不写正文、邀请码、
   回信内容。回复使用临时文件并在发送后删除；临时目录在 root-only 的 ext4 `state_dir/work`。
6. **白名单精确匹配**：只认私有 `mail-policy.json` 中精确的发件邮箱 + 姓名 + 学号匹配。
   不按域名放行，不根据邮件自报身份自动开户；未知发件人一律进待办。

## 成员邮件模板

自动处理只认以下两种主题和按行填写的字段（支持全角/半角冒号，值可带 `【】`）：

```text
主题：[lab-enroll] 新账号
（已有成员新增设备时主题为：[lab-enroll] 新增设备）

姓名：<姓名>
学号/工号：<学号或工号>
用户名：<期望的 Linux 用户名>
设备名：<设备名>
用途：<用途，可省略>
```

- `用户名` 需满足 `^[a-z][a-z0-9_-]{1,31}$`，不能与现有 Linux 账户/有效邀请冲突；
- 新账号要求名册条目有 `invite_new` 动作，新设备要求有 `invite_new_device` 动作且条目里写有
  同一个 `username`；
- 缺字段、字段冲突、名册不匹配、已有账户却走新账号申请、重复有效邀请、触发限流等
  都不会自动处理，而是进入 `pending/`；
- 常见咨询由 `policy.json` 的 `faq` 规则匹配：`all_of` 全部命中、`any_of` 至少命中一个、
  `none_of` 任意命中即排除；同时命中多条规则视为歧义，进入待办。

## 文件与路径

| 路径 | 说明 |
|---|---|
| `/opt/lab/lib/mail/` | Python 源码（仅 stdlib） |
| `/opt/lab/bin/lab-mail` | CLI 入口：`serve` / `once` / `status` / `pending` / `check-policy` |
| `/opt/lab/mail/bin/agently-cli` | 固定版本 Linux CLI（root 可执行） |
| `/etc/lab/mail.json` | 服务配置（0600 root） |
| `/etc/lab/mail-policy.json` | 私有名册 + FAQ（0600 root，真实值只在站机/私有 `group/`） |
| `/var/lib/lab/mail/` | 状态目录（0700 root）：`mail.sqlite3`、`audit.jsonl`、`pending/`、`work/`、`agent/`、`.local/share/agently-cli/`（加密 keychain） |
| `/etc/systemd/system/lab-mail.service` | systemd unit（root；不依赖 Windows interop） |

真实邮箱地址、白名单邮箱、姓名、学号、FAQ 私有内容只写入站机配置文件，不进入主仓库。
配置模板见 `config.example.json`，策略模板见 `policy.example.json`（均为占位符，加载前需替换）。

## 部署

依赖：已部署 `lab-enroll`（`/opt/lab/bin/lab-enroll-admin`、`/etc/lab/enroll.json`）。

```bash
# 先干跑
sudo bash lab/deploy/install-mail.sh --dry-run --mailbox '<AGENT_MAILBOX_ADDRESS>'

# 安装（首次以 observe 模式启动）
sudo bash lab/deploy/install-mail.sh --mailbox '<AGENT_MAILBOX_ADDRESS>'
```

安装器会把固定版本 `@tencent-qqmail/agently-cli-linux-x64` 二进制装到
`/opt/lab/mail/bin/agently-cli`（校验 sha512；离线可用 `--cli-bin <file>`）。
若目标机已有 Windows 用户 `a` 的 CLI 登录态，请执行一次登出，避免其他 WSL 用户通过
interop 复用：

```bash
# 仅在 Windows 侧 CLI 已登录过时需要；在 Windows cmd 中运行
agently-cli auth logout
```

### 首次授权（root-only 配置目录）

```bash
sudo env HOME=/var/lib/lab/mail AGENTLY_CLI_CONFIG_DIR=/var/lib/lab/mail/agent \
  AGENTLY_CLI_NO_UPDATE_NOTIFIER=1 /opt/lab/mail/bin/agently-cli auth login
```

按输出链接在浏览器完成 OAuth 后，验证：

```bash
sudo env HOME=/var/lib/lab/mail AGENTLY_CLI_CONFIG_DIR=/var/lib/lab/mail/agent \
  AGENTLY_CLI_NO_UPDATE_NOTIFIER=1 /opt/lab/mail/bin/agently-cli +me
```

> OAuth 登录可能输出一次性链接/验证码，只应发给管理员本人，不要转发到群里或写进日志。

### 配置策略并开启

1. 编辑 `/etc/lab/mail-policy.json`：按私有名册添加白名单条目和 FAQ；
2. 校验并重启（策略在服务启动时加载）：
   `sudo /opt/lab/bin/lab-mail check-policy --config /etc/lab/mail.json && sudo systemctl restart lab-mail`；
3. Phase 0：保持 `mode: "observe"`，观察 `pending/` 中的分类结果：

   ```bash
   sudo /opt/lab/bin/lab-mail once --config /etc/lab/mail.json
   sudo /opt/lab/bin/lab-mail pending --config /etc/lab/mail.json
   sudo /opt/lab/bin/lab-mail status --config /etc/lab/mail.json
   ```

4. 确认无异常后，把 `/etc/lab/mail.json` 的 `mode` 改为 `"active"`，并按需打开
   `auto_invite` / `faq`，然后 `sudo systemctl restart lab-mail`。

> `mode=active` 但 `roster` 为空时，所有来件都会进 `pending/`，不会自动回信；补好名册并
> 重启后即按规则自动处理。

## 限流与错误处理

- 默认轮询 60s、每次拉取 20 条；全局自动回复上限 20 封/天（Agent Mail 自身配额 50 封/天），
  单发件人 2 封/天、1 个邀请/天、1 条 FAQ/天；
- 以 `message_id` 为主键去重，并用 `rfc_message_id` 二次去重；
- 邀请创建成功但回信失败：保存已生成的正文在状态库（0600）中重试同一封回复，不重复建邀请；
  重试次数耗尽后转 `pending/` 并把 `invite_id` 留给管理员撤销；
- 平台自身/自动发件人（`agent.qq.com`、本邮箱、`noreply` 等）直接标记 ignored，不读取正文；
- 服务每 30 分钟自动执行 `agently-cli auth refresh` 续期（访问令牌约 1 小时有效）；
  轮询遇到授权失效（CLI exit 3）时也会立即尝试刷新并重试一次。若刷新令牌本身失效（如被吊销），
  日志会记录并退避，此时由管理员重新完成 root OAuth 登录后重启服务。

## 审计与待办

- `/var/lib/lab/mail/audit.jsonl`（0600）：`mail.received` / `mail.ignored` / `mail.pending` /
  `mail.invite_created` / `mail.reply_sent` / `mail.reply_failed` 等；
- `/var/lib/lab/mail/pending/<hash>.json`（0600）：待人工/后续 labops 处理的邮件元数据与纯文本；
  `lab-mail pending` 只显示元数据摘要。

## 测试

```bash
cd lab
python -m unittest tests.test_mail -v
```

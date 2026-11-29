# 一人一钥：迁移计划（P0 生成，P1 应用）

## 现状

- `<LAB_USER>` 与 `publicuser` 共用同一把公钥：`<USER_ID>@zju`。
- 旧的 `lab-users.sh` 会把 `/home/<ADMIN_USER>/.ssh/authorized_keys` 复制给每个新成员。
- 结果：一把私钥泄露 = 多个账户 + `labusers` 的 `NOPASSWD: ALL`。

## 目标

| 账户 | 密钥 | 说明 |
|---|---|---|
| `<LAB_USER>` | `~/.ssh/lab_ed25519`（本人持有） | P1 生成并替换；旧 key 验证后删除 |
| `publicuser` | 专用 key（密码管理器保管） | 不与个人 key 共用；季度轮换 |
| 其他成员 | 每人自己的 `lab_ed25519.pub` | 通过 `lab-users.sh --set-key` 安装 |
| `labexec` | Windows `labrunner` 专用 key | `restrict,command="/opt/lab/bin/labd-exec-bridge"`；无 shell |

## 步骤（P1）

1. 成员在本机生成密钥：
   ```bash
   ssh-keygen -t ed25519 -a 100 -f ~/.ssh/lab_ed25519 -C "<user>@<host>"
   ```
2. 把 `~/.ssh/lab_ed25519.pub` 交给管理员，或由管理员执行：
   ```bash
   sudo -n /opt/lab/bin/lab-users --set-key <user> /path/to/<user>.pub
   ```
3. 验证新 key 能登录：
   ```bash
   ssh -p 2222 -i ~/.ssh/lab_ed25519 <user>@192.0.2.10 'id'
   ```
4. 从该用户的 `authorized_keys` 删除旧共享 key（保留备份），并记录指纹。
5. `publicuser` 的 key 单独生成，存密码管理器；每季度轮换一次。
6. 所有操作写入 `audit`（P1 labd 上线后）。

## 注意

- 不要把私钥放进 `deploy/keys/` 或任何 git 仓库。
- `authorized_keys` 的权限：`~/.ssh` 700，`authorized_keys` 600，属主为账户本人。
- 旧共享 key 删除前，先确认没有自动化脚本还在用它；`lab-worker.ps1` 不需要 SSH 到 WSL，当前无此依赖。

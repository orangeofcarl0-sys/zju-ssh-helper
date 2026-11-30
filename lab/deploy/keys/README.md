# deploy/keys/

只放**公钥**（`*.pub`）和说明；私钥、密码、DPAPI 密文永不入库。

> `.gitignore` 目前忽略 `*.pub`，所以公钥默认也不入库。需要留档时记录
> **指纹 + 账户 + 设备标签 + 日期**（文本即可），不要用 `git add -f` 强加公钥。

当前 enrollment / 轮换 / 吊销由管理员按
[`../../../docs/MCP-ADMIN-RUNBOOK.md`](../../../docs/MCP-ADMIN-RUNBOOK.md) 手工执行；
`lab-keyctl` 与自助入口仍是 P2 目标，见
[`../../../docs/MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md`](../../../docs/MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md)。

放公钥时的命名建议：

```text
<user>-<device>.pub
```

并在提交说明里写清：账户、设备标签、指纹、登记日期。**不要**把私钥放到这里，
也不要提交 `authorized_keys` 的完整内容。

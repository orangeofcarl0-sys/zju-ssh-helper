# 发布与获取（GitHub Releases）

> **公开工具从 Releases 下载**；真实连接参数 `group/config.local.json` 仍由管理员私下发。
> 最新发布：<https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest>

---

## 1. 资产

| 文件 | 内容 | 适用 |
|---|---|---|
| `zju-ssh-helper-v2026.12.01.zip` | 完整公开源码快照：`client/` + `lab-mcp/` + `lab/` + `docs/` + `tools/` | 想看全部代码/文档，或自己构建 |
| `zju-ssh-v1.5.1-windows.zip` | Windows 客户端（GUI + CLI + 连接日志 monitor） | 客户端用户 |
| `zju-ssh-v1.5.1-macos.zip` | macOS / Linux 客户端（CLI） | 客户端用户 |
| `lab-mcp-0.2.0.zip` | 独立 MCP 工具（安装器 + 示例配置） | 已有自己 labd 的用户；组员需另配 `config.local.json` |
| `SHA256SUMS.txt` | 以上 zip 的 SHA256 | 校验完整性 |

**不包含**：`group/config.local.json`、`group/privacy.local.json`、`group/ops/`。
这些只在私有仓库 `zju-ssh-group` 或管理员私下发的 `group-<ver>.zip` 里。

---

## 2. 组员怎么用

### 2.1 只需要 MCP

1. 下载完整包 `zju-ssh-helper-v2026.12.01.zip`（或 `lab-mcp-0.2.0.zip`）；
2. 向管理员要 `group/config.local.json`，放到解压目录的 `group/`；
3. 安装：

   ```powershell
   cd lab-mcp
   .\install.ps1 -User <LAB_USER>
   ```

   ```bash
   cd lab-mcp
   bash install.sh --user <LAB_USER>
   ```

4. 把生成的 `mcp-config.json` 合并进客户端，重启。

### 2.2 用组内 zip

管理员发 `group-<ver>.zip` 时，解压后自带：

```text
lab-mcp/
group/config.local.json
docs/
README.txt
```

直接 `cd lab-mcp` 安装即可，不需要再单独放配置。

### 2.3 只用客户端

下载对应平台的 `zju-ssh-v1.5.1-*.zip` 即可；客户端不需要 `group/` 配置，
按 [`../client/README.md`](../client/README.md) 的快速开始填写工作站地址和账户。

---

## 3. 校验

```powershell
# Windows
certutil -hashfile zju-ssh-helper-v2026.12.01.zip SHA256
```

```bash
# macOS / Linux
shasum -a 256 -c SHA256SUMS.txt
```

`SHA256SUMS.txt` 必须与下载的 zip 在同一目录。

---

## 4. 维护者发布流程

```powershell
# 1. 在干净的工作树上构建（会先跑 public-privacy）
.\tools\build-release.ps1 -Version 2026.12.01

# 2. 打 tag 并推送
git tag -a v2026.12.01 -m "zju-ssh-helper v2026.12.01"
git push origin v2026.12.01

# 3. 创建 GitHub Release 并上传资产
gh release create v2026.12.01 `
  --title "zju-ssh-helper v2026.12.01" `
  --notes-file .\dist\release\v2026.12.01\RELEASE-NOTES.md `
  .\dist\release\v2026.12.01\*.zip `
  .\dist\release\v2026.12.01\SHA256SUMS.txt
```

发布前必须确认：

- `tools/public-privacy.ps1` 为 0；
- 完整包不含 `group/`、密钥、真实账号/路径；
- 客户端 zip 与 `SHA256SUMS.txt` 一致；
- Release 里不附加 `group-<ver>.zip`（私有包只走私聊/私有存储）。

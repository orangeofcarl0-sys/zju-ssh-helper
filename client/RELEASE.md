# 发布流程（RELEASE）

客户端在单仓库 `zju-ssh-helper` 的 `client/` 内，**不再同步公开镜像**：
`orangeofcarl0-sys/zju-ssh` 已删除，不再提供历史 Release；后续版本只随组内仓库/zip 分发。

发布受**三道门**约束，全部通过才能打包分发。规则正则以
[`release/release-gate.ps1`](release/release-gate.ps1) 为唯一事实源，本文只描述、不复制。

---

## 三道门

| 门 | 载体 | 检查内容 | 性质 |
|---|---|---|---|
| **质量门** | `release-gate.ps1` §1–2 | 文件齐套、单层 UTF-8 BOM、PowerShell 语法、sh 必须 LF、版本号四处一致、`-ReleaseTag` 与版本对应、工作树干净 | 阻断 |
| **隐私门** | `release-gate.ps1` §3 | `client/` 跟踪文件逐行扫描通用敏感模式；本地运行时额外加载 `group/privacy.local.json` 的精确模式 | 阻断 |
| **监测门** | `.github/workflows/ci.yml` + §4 | push/PR 时 CI 复跑整门；本地 §4 跑 `smoke-test.ps1` 冒烟回归 | 阻断 |

本地过门：

```powershell
powershell -NoProfile -File release\release-gate.ps1 -ReleaseTag v<新版本>
```

---

## 隐私门扫什么

- **通用规则**（公开树里保留）：私网地址（10.x / 192.168.x / 172.16–31.x）、
  电子邮箱、SSH 公钥体、私钥材料、密码字面量、疑似 DPAPI 密文的长 base64、
  `C:\Users\<name>`、`DESKTOP-*`、内部凭据文件引用。
- **精确规则**（不入库）：真实工作站地址、机器名、内部账户名等放在
  `group/privacy.local.json`；本地过门时自动追加，CI/公开环境没有该文件。

文档示例一律使用 RFC 5737 保留段（如 `192.0.2.10`）或 `<LAB_HOST>` 占位符。

人工清单（脚本末尾会再次提醒，需发布者逐条确认）：
真实姓名/学号/工号/房间号/群号/截图未混入；两平台包解压可用。

---

## 版本号出现位置（发版前统一改，§2 会核对）

1. `zju-common.psm1` → `$script:ToolVersion`
2. `zju-ssh.sh` → `TOOL_VERSION`
3. `README.md` 首行 `> vX.Y.Z`
4. `zju-ssh-gui.ps1` XAML `verText` 占位文本（运行时以 `Get-ToolVersion` 为准）

根 README 的 footer 也声明版本，由 `tools/doc-lint.ps1` 校验。

---

## 发布步骤

```text
1. 改版本号（上面 4 处）
2. 本地过门  powershell -NoProfile -File release\release-gate.ps1 -ReleaseTag vX.Y.Z
3. 打包      powershell -NoProfile -File release\package.ps1
4. 提交       git add -A && git commit -m "release: vX.Y.Z"
5. （可选）在当前仓库打 tag： git tag vX.Y.Z
6. 把 dist\zju-ssh-vX.Y.Z-windows.zip / -macos.zip / SHA256SUMS.txt
   发给组内，或按 [`../docs/RELEASES.md`](../docs/RELEASES.md) 发布到 GitHub Releases。
```

没有自动 Release 工作流；公开资产由仓库根的
[`../tools/build-release.ps1`](../tools/build-release.ps1) 构建，再用 `gh release create` 上传。
`dist/` 已 gitignore，产物只用于分发。

---

## 组内分发（客户端）

| 方式 | 适用 | 做法 |
|---|---|---|
| GitHub Releases | 所有成员（推荐） | 从 [`Releases`](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest) 下载 `zju-ssh-v1.5.1-*.zip` |
| 源码 | 开发/贡献者 | clone `zju-ssh-helper`，直接用 `client/`（需要跑门禁时） |
| 私发 zip | 离线/内网 | 管理员跑 `release/package.ps1`，把两个平台的 zip + `SHA256SUMS.txt` 私下发出 |

组员按 [`README.md`](README.md)「快速开始」解压/运行，反馈附 `doctor` 一键诊断。
MCP 工具在仓库根 `lab-mcp/`，与客户端分开分发；见
[`../lab-mcp/README.md`](../lab-mcp/README.md)。

---

## 公开仓库与回滚

- `orangeofcarl0-sys/zju-ssh` 已删除，**不再推送**；不要手动 `git push` 到它。
- 本仓库当前 **public**；公开前审计（文本 / 截图 / Git 历史）已完成，CI 的
  `public-privacy` 也已改为阻断。后续发布只需：
  1. 重跑 `release-gate.ps1` 与 `tools/public-privacy.ps1`；
  2. 构建资产并创建 GitHub Release（见 [`../docs/RELEASES.md`](../docs/RELEASES.md)）。
- 只有 `group/` 是私有的（已 gitignore）。
- 发布包有问题时：撤回 zip、在组内公告，修复后升 patch 版本重发；不要覆盖同名 zip
  而不改哈希。

---

## 转正条件（组内）

- [ ] CI（gate）全绿
- [ ] 两平台包解压可用，脚本能跑
- [ ] 至少一名组员校内 + 一名校外实测 `ssh zju` 通过
- [ ] 隐私门人工清单过一遍

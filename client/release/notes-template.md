## zju-ssh vX.Y.Z（组内发布）

> 本版本随 `zju-ssh-helper` 单仓库 / 组内 zip 分发；公开镜像 `zju-ssh` 已删除，
> 不再提供历史 Release。完整说明见本目录 `README.md`。

### 文件

- `zju-ssh-vX.Y.Z-windows.zip` —— Windows：GUI + CLI + 工作站连接日志 monitor
- `zju-ssh-vX.Y.Z-macos.zip` —— macOS / Linux：CLI（zju-ssh.sh）
- `SHA256SUMS.txt` —— 完整性校验（Windows: `certutil -hashfile <文件> SHA256`；macOS/Linux: `shasum -a 256 -c SHA256SUMS.txt`）

### 上手四步

1. 解压到**纯英文路径**；
2. Windows 双击 `Start-GUI.bat`（或命令行 `zju-ssh.ps1 init`）；macOS/Linux 运行 `bash zju-ssh.sh init`；
3. 按提示填写工作站地址与 SSH 账户，点「生成/复制我的公钥」发给工作站管理员；
4. 开通后，任何网络下 `ssh zju` —— 校内直连、校外自动走隧道，配置永不需要改。

### 反馈

把网络环境（校内/校外）、GUI「自检」一键复制的诊断输出、时间点发给管理员。

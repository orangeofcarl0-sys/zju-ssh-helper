<a id="p1"></a>

# 课题组工作站接入与使用手册

> 工作站实际地址见组内配置文件（完成邮件自助登记后自动获取）。  [获取 lab-mcp](#p2)　·　[地址与接入选择](#p3)　·　[aTrust](#p4)　·　[ZJU Connect](#p5)　·　[ZJU SSH Helper](#p7)　·　[邀请登记与安装](#p9)　·　[邮件自助开户](#p17)　·　[六项参数](#p10)　·　[Codex 设置](#p11)　·　[Antigravity 设置](#p13)　·　[确认接通](#p15)　·　[常见问题](#p16)

首次使用，请通过**邮件自助申请**开通个人 SSH 账号。每人独立账号，每台电脑登记一把公钥；已有账号继续用原用户名，换电脑按“新增设备”申请。校园上网账号、电脑登录名、Codex 或 Google 账号都不能代替 Linux 用户名。

### 申请前　登记发件邮箱

先联系工作站管理员，提供发件邮箱、姓名、学号/工号和期望的 Linux 用户名，请管理员把发件邮箱加入自助申请名册并告知工作站邮箱地址。只有名册中的发件邮箱会收到自动回信；未登记、格式不符或用户名已存在的邮件只进入待办。用户名须以小写字母开头，只含小写字母、数字、下划线或连字符，长度 2–32 位，且不能与现有账号重名。

### 发送申请邮件

用名册登记的发件邮箱，向管理员公布的工作站邮箱发送邮件，主题和正文如下：

```text
收件人：<工作站邮箱>
主题：[lab-enroll] 新账号

姓名：<姓名>
学号/工号：<学号或工号>
用户名：<期望的用户名>
设备：<设备名>
用途：<用途>
```

每个字段单独一行，`用途` 可省略。已有账号要新增设备时，主题改为 `[lab-enroll] 新增设备`，正文填写同一姓名、学号/工号和原用户名，前提是名册已登记该用户名。

### 收到邀请后自动开户

站侧核对名册和模板后，自动生成一次性邀请并只回复原发件邮箱。回信含用户名、邀请码、有效期、登记地址、TLS 证书指纹、脚本地址和运行命令；核对登记地址与 TLS 指纹无误后按[第 9 页](#p9)运行 `lab_enroll.py`，自动建号（无 sudo，加入 `labmembers`）、登记公钥、准备个人工作区并下载校验解压组内包，演示见[第 17 页](#p17)。

### 申请与开通各环节信息

| 环节信息 | 如何使用 |
| --- | --- |
| 工作站邮箱地址 | 用已登记发件邮箱发送 `[lab-enroll] 新账号` 或 `[lab-enroll] 新增设备` |
| 名册登记确认 | 管理员预先登记发件邮箱、姓名、学号/工号和用户名；四项须与邮件正文一致 |
| 一次性邀请回信 | 只回复原发件邮箱；核对登记地址和 TLS 指纹后按[第 9 页](#p9)运行，邀请码勿转发 |
| 登记成功输出 | 脚本自动输出用户名、个人工作区、公钥指纹、主机指纹、组内包校验值和下一步命令 |
| 常见咨询 | 名册邮箱命中 FAQ 时自动回复静态答案；未命中或含糊转待办 |

后续按[第 3 页](#p3)核对网络、[第 9 页](#p9)登记安装；更新工具见[本项目发布页](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest)，[第 10 页](#p10)至[第 15 页](#p15)配置验证，遇错查[第 16 页](#p16)。

---

<a id="p2"></a>

## 02　获取 lab-mcp 安装包与组内配置

Codex 和 Antigravity 都通过本机 lab-mcp 连接工作站。登记脚本 `lab_enroll.py` 会自动下载并解压组内包；只有单独更新或重装 lab-mcp 时，才从发布页下载。

### 方式一　一次性邀请自动获取（推荐）

按[第 1 页](#p1)发送申请邮件、收到一次性邀请后，按[第 9 页](#p9)运行 `lab_enroll.py`（校外无法直连登记地址时先按[第 3 页](#p3)接入校园网）。登记成功后，当前目录会生成 `lab-enroll-<用户名>/`，内含 `lab-mcp/`、`group/config.local.json` 和 `docs/`，无需另行领取或下载组内包。打开该文件夹，按[第 3 页](#p3)核对地址。

### 方式二　从本项目最新发布页下载

[github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest)

展开 Assets，只装 MCP 选 lab-mcp- 开头的 ZIP，需要手册、对话示例或助手选 zju-ssh-helper-v 开头的完整包；另下载同页的 SHA256SUMS.txt。

![图 1　本项目发布页的下载列表。lab-mcp-0.6.1.zip 为独立包示例，版本更新后按前缀选择。](images/handbook/releaseassets.png)

*图 1　[本项目发布页](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest)的下载列表。lab-mcp-0.6.1.zip 为独立包示例，版本更新后按前缀选择。*

下载的公开包不含组内配置。请保留登记脚本解压出的 `group/config.local.json`，把公开包的 `lab-mcp` 放到与 `group` 同级目录，不要覆盖已有 `group`。用 Agent 打开下载文件后发送下文。

> **发给 Agent**
>
> 请按 SHA256SUMS.txt 同名记录校验 ZIP，缺同名记录或不符即停止。通过后解压到新目录，保留已有 group/config.local.json，确认 lab-mcp 与 group 同级，告诉我应打开哪个上级文件夹。不覆盖文件，不显示配置内容，不运行脚本。

### 解压后核对目录

打开 Agent 指明的文件夹，确认 `lab-mcp` 与 `group` 同级，组内配置在 `group\config.local.json`，勿放入 `group.example`。完整包 docs 内有 WORKSTATION-HANDBOOK.md 和 [AGENT-PROMPTS.txt](AGENT-PROMPTS.txt)。

> **选包提示**　Windows 助手用于校外接入（[第 7 页](#p7)），单独下载不含 lab-mcp。请勿选 Source code。

[返回首页](#p1)

---

<a id="p3"></a>

## 03　本组工作站地址与校外接入

本组工作站的 SSH 地址为 组内包中 lab_host 的值，端口为 2222。连接的是工作站的 Linux 环境（WSL）。收到一次性邀请回信后，先确认电脑能否到达工作站及回信中的登记地址，再决定是否需要校外接入工具。

### 工作站地址从哪里查

一次性邀请回信中的登记地址已含工作站地址；完成[第 9 页](#p9)登记后，打开生成的 `lab-enroll-<用户名>/`（同时包含 `lab-mcp` 和 `group`），后续连接检查和安装都从这里开始。

在离线手册本页点“选择组内配置”，打开 `group\config.local.json`，或直接用记事本查看。`lab_host` 是工作站地址，`lab_port` 是 SSH 端口，对应[第 10 页](#p10)的 `LAB_HOST` 和 `LAB_PORT`。

### 按当前网络选择一种接入方式

| 接入方式 | 适用情况 | 操作页 |
| --- | --- | --- |
| 校内直连 | 校内网络已能访问工作站，无需另装客户端 | [第 9 页](#p9) |
| aTrust | 首次在校外接入，优先用学校的新版 RVPN 客户端 | [第 4 页](#p4) |
| ZJU Connect | 已安装这款校园网客户端，可用它连接工作站 | [第 5 页](#p5)、[第 6 页](#p6) |
| ZJU SSH Helper | 希望保存连接信息，方便在校内外切换 | [第 7 页](#p7)、[第 8 页](#p8) |

### 确认工作站是否可达

完成登记、拿到 `group\config.local.json` 后，用 Agent 打开 `lab-enroll-<用户名>/` 发送以下指令；若无法直连（或尚未登记且连不上登记地址），请按上表选择一种校外接入方式，接通后再检查同一端口。

> **发给 Agent**
>
> 请读取 group\config.local.json 中的工作站地址和端口，只检查到这台工作站该端口的 TCP 连接。告诉我能否连通，不登录、不改设置，也不要输出完整地址。

> **接通之后**　首次使用转[第 9 页](#p9)。已经配置过 lab 的，直接按[第 15 页](#p15)查工作站状态。切换接入方式前，先断开原来的校园隧道。

[返回首页](#p1)

---

<a id="p4"></a>

## 04　aTrust　浙大新版 RVPN

学校新版 RVPN 支持 SSH。首次校外接入先用校园上网账号连进校内，再由 Agent 用个人 SSH 账号连工作站。

### 下载并安装客户端

在浏览器打开[浙大新版 RVPN](https://vpn.zju.edu.cn/)（vpn.zju.edu.cn）。点右上角“下载客户端”，选 Windows，点击“立即下载”。打开安装包，点“立即安装”，完成后从桌面启动 aTrust。

![图 2　浙大新版 RVPN 使用指南中的 Windows 客户端下载窗口。](images/handbook/vpnget.png)

*图 2　[浙大新版 RVPN 使用指南](https://itc.zju.edu.cn/_upload/article/files/4c/f2/dce9497346f385227e317912d3e0/385076f5-0101-4797-ba37-8a8b388aea31.pdf)中的 Windows 客户端下载窗口。*

### 选择上网账号并完成验证

确认登录页上方写着“上网账号”。如果当前显示“IDC 运维账号”，在下方切换登录方式。输入本人的校园上网账号和上网密码，点“登录”，在客户端内输入手机收到的短信验证码。

![图 3　浙大登录指引中的账号切换入口。图中账号为校方示例。](images/handbook/atrustlogin.jpg)

*图 3　[浙大登录指引](https://itc.zju.edu.cn/_upload/article/files/4c/f2/dce9497346f385227e317912d3e0/385076f5-0101-4797-ba37-8a8b388aea31.pdf)中的账号切换入口。图中账号为校方示例。*

### 保持客户端在线

登录后保持 aTrust 在线，按[第 3 页](#p3)复查端口。连通后转[第 9 页](#p9)或[第 15 页](#p15)。若只能打开校内网页，先确认已用新版客户端登录。

> **连接提示**　按[学校校外接入说明](https://itc.zju.edu.cn/2021/0615/c49798a2395843/page.htm)，旧版 RVPN 已不再支持 SSH。使用新版客户端前先退出 WebVPN，若有其他软件的 TUN 干扰路由，先暂停再重试。

[返回首页](#p1)

---

<a id="p5"></a>

## 05　ZJU Connect　安装与账号设置

已安装 ZJU Connect 的成员可用它的 RVPN 功能。下图采用开源客户端 ZJU Connect for Windows 1.2.0，选择这条路径时无需同时启动学校的 aTrust 客户端。

### 下载 Windows 图形客户端

打开[ZJU Connect 发布页](https://github.com/Mythologyli/ZJU-Connect-for-Windows/releases/latest)，展开 Assets。可下载安装程序 ZJUConnectForWindowsInstaller.exe，也可下载 ZJU-Connect-for-Windows.zip，完整解压后运行 ZJUConnectForWindows.exe。保留同目录的内核和驱动文件。

### 输入本人校园上网账号

在主窗口选“文件”中的“设置”，切到“通用”，填写“网络账号”和“网络密码”。这里用校园上网账号。网络密码可能与浙大通行证密码不同。

![图 4　通用设置。账号与密码留空，使用时由本人填写。](images/handbook/zcaccount.png)

*图 4　[通用设置](https://github.com/Mythologyli/ZJU-Connect-for-Windows/blob/master/settingwindow/settingwindow.ui)。账号与密码留空，使用时由本人填写。*

### 核对 RVPN 设置

切到“RVPN”，“RVPN 模式”选 aTrust，“登录方式”选“上网账号”，服务器地址填 vpn.zju.edu.cn，服务器端口填 443，保留“自动设置路由”并点“应用”。

![图 5　客户端设置页中的 RVPN 选项。图 4、图 5 由原版界面文件离线加载。](images/handbook/zcrvpn.png)

*图 5　[客户端设置页](https://github.com/Mythologyli/ZJU-Connect-for-Windows/blob/master/settingwindow/settingwindow.ui)中的 RVPN 选项。图 4、图 5 由原版界面文件离线加载。*

> **区分两个端口**　443 连学校网关，工作站端口 2222 填在 lab 配置里，下一步见[第 6 页](#p6)。

[返回首页](#p1)

---

<a id="p6"></a>

## 06　ZJU Connect　建立校园网连接

回到主窗口，在右侧“工作模式”选 RVPN。网页认证登录和有线网 L2TP 用于其他上网场景。已经连上学校 aTrust 客户端时，不需要同时开启这一条连接。

### 为工作站连接启用 TUN

本组 lab-mcp 会调用本机 SSH 直接连工作站，只开浏览器系统代理时，这类直连请求可能到不了校内。勾选“TUN 模式”后，发往校园网的流量会经虚拟网卡和路由送出去。

![图 6　主窗口。右侧选 RVPN，下方勾选 TUN 模式。按原版界面离线展示。](images/handbook/zchome.png)

*图 6　[主窗口](https://github.com/Mythologyli/ZJU-Connect-for-Windows/blob/master/mainwindow.ui)。右侧选 RVPN，下方勾选 TUN 模式。按原版界面离线展示。*

按[客户端的连接提示](https://github.com/Mythologyli/ZJU-Connect-for-Windows/blob/master/zjuconnectmode.cpp)，如果出现权限不足，完全退出程序，右键单击程序图标，选“以管理员身份运行”，再勾选“TUN 模式”。没有管理员权限时，请联系电脑管理员。

### 连接、核对与断开

点击“连接服务器”。按出现的提示完成图形验证或短信验证。左侧显示连接过程，按钮变为“断开服务器”后，还要等认证完成。无需再点“设置系统代理”。

按[第 3 页](#p3)复查工作站的 2222 端口。首次使用按[第 9 页](#p9)继续，已经装好 lab 的成员按[第 15 页](#p15)验证。连接期间保留客户端，结束后点击“断开服务器”。

> **网页能开，Agent 连不上**　核对“TUN 模式”和[第 5 页](#p5)的“自动设置路由”都已勾选。若有其他代理软件接管校园流量，先暂停它再用本客户端重连。

[返回首页](#p1)

---

<a id="p7"></a>

## 07　ZJU SSH Helper　填写本组连接信息

本项目的 Windows 客户端“ZJU SSH 助手”会先试直连工作站，若无法直连再建立校外隧道。助手按需下载 zju-connect 内核，无需同时运行[第 5 页](#p5)的图形客户端。

### 下载并打开助手

已解压完整包可直接打开其中的 client 文件夹，或从[本项目发布页](https://github.com/orangeofcarl0-sys/zju-ssh-helper/releases/latest)的 Assets 下载 zju-ssh-v 开头、-windows.zip 结尾的助手包并解压。双击 Start-GUI.bat，点击左侧“设置”。

![图 7　ZJU SSH 助手设置。已展开“高级”，SSH 端口改为 2222，个人信息留空。](images/handbook/helperform.png)

*图 7　[ZJU SSH 助手设置](../client/README.md)。已展开“高级”，SSH 端口改为 2222，个人信息留空。*

### 对照本组资料填写

| 设置项 | 本组填写方法 |
| --- | --- |
| 工作站地址、SSH 端口 | 分别填[第 3 页](#p3)的 lab_host 和 2222。助手默认端口为 22，须改为 2222 |
| ZJU SSH 账户 | 填一次性邀请回信或登记成功输出中的用户名，即 `LAB_USER` |
| 校园网/VPN 上网账号、上网密码 | 填本人校园上网账号和密码 |
| 通道模式 | 选择 TUN。首次启用按系统提示授权 |
| 高级设置 | ssh 别名可保留 zju。新版网关可填 vpn.zju.edu.cn:443，工作站地址不要填在这里 |

点“保存配置”后，助手会写入 SSH 别名。SOCKS 模式依赖这个别名，而本组 lab-mcp 默认连接实际地址，不会自动使用 zju 别名。请选择 TUN，按[第 10 页](#p10)填写六项参数，`LAB_HOST` 仍填工作站地址。

[返回首页](#p1)

---

<a id="p8"></a>

## 08　ZJU SSH Helper　连接与日常使用

保存设置后返回“主页”，核对上方的工作站和端口，点“一键连接 ZJU”。校内可达时，助手会提示可以直连。切换到家庭网络后，再点同一个按钮即可。

![图 8　助手主页。图中为未配置状态，首次使用请先按第 7 页保存配置。](images/handbook/helperhome.png)

*图 8　[助手主页](https://github.com/orangeofcarl0-sys/zju-ssh-helper/blob/main/client/zju-ssh-gui.ps1)。图中为未配置状态，首次使用请先按[第 7 页](#p7)保存配置。*

### 校外连接与二次验证

首次在校外连接时，助手会按需下载内核和 TUN 驱动。若 Windows 提示授权，核对程序后允许。查看“实时日志”和验证区，图形验证页未自动打开时点“打开验证码网页”。

![图 9　短信验证区。收到验证码后在左侧填写，点“提交验证码”。](images/handbook/helperauth.png)

*图 9　[短信验证区](https://github.com/orangeofcarl0-sys/zju-ssh-helper/blob/main/client/zju-ssh-gui.ps1)。收到验证码后在左侧填写，点“提交验证码”。*

连接后按[第 3 页](#p3)检查端口。首次使用转[第 9 页](#p9)，已装好 lab 的转[第 15 页](#p15)。“自检并复制诊断信息”只能检查网络和助手状态，MCP 是否接通须在 Agent 内验证。反馈报错时请隐去个人信息。

### 公钥登记与退出

助手“生成/复制公钥”默认使用 `id_ed25519.pub`，而本组安装器默认使用 `lab_ed25519`。按[第 9 页](#p9)运行 `lab_enroll.py` 时，脚本会自动检查或生成 `~/.ssh/lab_ed25519` 并登记其公钥，无需点击助手的公钥按钮；已有完整密钥对会直接复用，若只缺其中一个文件则会停止并提示。

> **停止连接**　关窗口时助手可能仍留在托盘。需要断开时，先点“停止校外隧道”。

[返回首页](#p1)

---

<a id="p9"></a>

## 09　一次性邀请登记并安装 lab-mcp

按[第 3 页](#p3)确认网络能到达工作站和回信中的登记地址后，使用一次性邀请完成建号、登记公钥、获取组内包并安装 lab-mcp。

> **本机所需软件**　Windows 需添加 [OpenSSH 客户端](https://learn.microsoft.com/zh-cn/windows-server/administration/openssh/openssh_install_firstuse)，并安装 [Python 3.9 或更高版本](https://www.python.org/downloads/windows/)。已有这两项即可继续。

### 第一步　核对邀请回信

用[第 1 页](#p1)登记的发件邮箱发送申请后，会收到站侧自动回复的一次性邀请（完整演示见[第 17 页](#p17)）。回信含用户名、邀请码、有效期、登记地址、TLS 证书指纹、脚本地址和运行命令。先核对登记地址和 TLS 证书指纹是否与管理员公布的组内信息一致；不一致请暂停并联系管理员。

邀请码仅限本人使用，勿转发。如回信丢失、邀请过期或姓名、学号/工号有误，请联系管理员处理。

### 第二步　运行 lab_enroll.py 完成登记

按回信中的脚本地址下载 `lab_enroll.py` 并核对 SHA256，在保存脚本的目录运行回信命令（Windows 用 PowerShell，macOS/Linux 用终端）：

```powershell
python lab_enroll.py --server https://<LAB_HOST>:8787 --tls-fingerprint SHA256:<TLS_CERT_FP> --code <邀请码> --name "<姓名>" --student-id <学号或工号>
```

脚本会检查 `~/.ssh/lab_ed25519` 与 `.pub`：都有则直接复用，都没有时询问并生成空口令 ed25519 密钥对，只缺其一则停止（使用其他密钥加 `--key <路径>`）。随后用 TLS 指纹核验登记服务，提交姓名、学号/工号、设备名和公钥；服务端核对邀请后自动建号（无 sudo，加入 `labmembers`）或为已有账号登记新设备，并准备个人工作区；脚本随即自动下载、校验、解压组内包到 `lab-enroll-<用户名>/`，同时将工作站主机公钥写入本机 `known_hosts`。

看到 `登记成功` 后继续；报错时把完整报错（隐去邀请码与隐私）发给管理员，勿自行修改 `authorized_keys` 或跳过校验。

### 第三步　安装 lab-mcp

脚本会打印下一步安装命令。用 Agent 打开生成的 `lab-enroll-<用户名>/`，将【个人用户名】替换为登记成功输出中的用户名后发送：

> **发给 Agent**
>
> 请使用【个人用户名】和登记成功的 `lab_ed25519` 私钥（若在别处请附上路径），按[第 3 页](#p3)核对工作站地址和 `known_hosts` 后，预检本组 install.ps1，列出改动，等我确认后再安装，告诉我个人配置文件的位置。

[安装器](MCP-ONBOARDING-MANUAL.md)读取 `group\config.local.json`，默认安装到 `%LOCALAPPDATA%\lab-mcp`；其中 `mcp-config.json` 供[第 10 页](#p10)使用。也可直接在 `lab-enroll-<用户名>\lab-mcp` 运行 `.\install.ps1 -User <用户名> -Test`（macOS/Linux 用 `bash install.sh --user <用户名> --test`）。

[返回首页](#p1)

---

<a id="p10"></a>

## 10　本组 lab 的六项环境变量

按本组默认设置安装，个人只需提供一次性邀请回信或登记成功输出中的用户名。如果密钥存在别处，或管理员另行指定了个人工作区，安装前把路径告诉 Agent。

### 对照本机生成的 mcp-config.json

打开[第 9 页](#p9)生成的文件，在 mcpServers 下找到 lab。服务类型选 STDIO。command 和 args 分别是本机的启动命令和参数，env 下是以下六项环境变量。

| 变量名 | 本组填写值 | 取值依据 |
| --- | --- | --- |
| `LAB_HOST` | 组内包中 lab_host 的值 | 取自 lab_host，只填地址 |
| `LAB_PORT` | 2222 | 取自 lab_port，单独一行 |
| `LAB_USER` | 个人 SSH 用户名 | 邀请回信或登记成功输出中的用户名，见[第 1 页](#p1) |
| `LAB_KEY` | 本机私钥的绝对路径 | 默认在本机 .ssh 目录下，以 `lab_ed25519` 结尾 |
| `LAB_REMOTE_CLIENT` | /opt/lab/bin/labd-client | 取自 remote_client，是工作站上的程序路径 |
| `LAB_WORKSPACE` | 工作区根目录\【用户名】 | 工作站的 Windows 个人工作区，默认按根目录和用户名生成 |

启动时 `LAB_HOST`、`LAB_USER`、`LAB_KEY` 三项必填。本组安装器会写好全部六项，按安装结果照填即可。`LAB_KEY` 填本机完整路径，默认对应 `%USERPROFILE%\.ssh\lab_ed25519`，不能填密钥内容。

【用户名】要换成一次性邀请回信或登记成功输出中的用户名。安装器按 `workspace_root` 推算路径，实际个人工作区由登记服务自动创建。只查状态可不填 `LAB_WORKSPACE`，收发文件和用作业默认目录需要这一项。

### 将配置填到正在使用的客户端

在离线手册本页点“选择安装文件”，选中 mcp-config.json。Codex 逐行复制键和值，Antigravity 按[第 14 页](#p14)合并 lab 整项。可回[第 3 页](#p3)核对组内配置。

> **填写位置**　只在客户端的 lab 项下填写，无需改 Windows 系统变量。见[项目参数说明](../lab-mcp/README.md)。

[返回首页](#p1)

---

<a id="p11"></a>

## 11　Codex 的 MCP 服务器设置

在 Codex 设置里添加本机服务 lab，已添加的电脑直接打开原条目核对。

### 打开服务器列表

点左侧栏底部“设置”，选“MCP 服务器”（MCP servers），右侧会列出已有服务，右上角是“+ 添加服务器”（+ Add server）。

![图 10　Windows 桌面端设置页。红框标出 MCP servers 和 Add server。](images/handbook/cdservers.png)

*图 10　[Windows 桌面端设置页](https://matagi.ai/blog/guides/how-to-add-mcp-servers-to-codex)。红框标出 MCP servers 和 Add server。*

### 添加或修改 lab

首次接入点“+ 添加服务器”，会打开“连接至自定义 MCP”表单。已有 lab 时，点该行右侧齿轮直接修改，不用重复添加。

![图 11　中文设置页。已有服务可点右侧齿轮，开关用于启用或停用。](images/handbook/cdlist.png)

*图 11　[中文设置页](https://www.xmsumi.com/detail/3325)。已有服务可点右侧齿轮，开关用于启用或停用。*

“名称”填 lab，模式选 STDIO，下方会出现启动命令和参数栏。若只见 URL 输入框，请切回 STDIO，远端地址填在[第 12 页](#p12)环境变量里。另见[Codex 设置说明](https://learn.chatgpt.com/docs/extend/mcp?surface=app)。

[返回首页](#p1)

---

<a id="p12"></a>

## 12　Codex 的启动参数与环境变量

确认类型选 STDIO，对照[第 9 页](#p9)安装文件，把启动命令、参数和[第 10 页](#p10)六项变量填入表单。

![图 12　添加服务器的表单。灰字为示例，实际值取自本机安装文件。](images/handbook/cdform.png)

*图 12　[添加服务器的表单](https://www.xmsumi.com/detail/3325)。灰字为示例，实际值取自本机安装文件。*

### 启动命令与参数

“启动命令”只填 command 值，“参数”按 args 顺序分开填，点“+ 添加参数”增行，按表对应填写。

| 启动命令 | 参数栏的填法 |
| --- | --- |
| py | 第一行填 -3，第二行填 lab_mcp.py 绝对路径 |
| python | 只填一行，填 lab_mcp.py 绝对路径 |

### 环境变量与保存

点“+ 添加环境变量”增行，按[第 10 页](#p10)六项逐行左填“键”、右填“值”，如 `LAB_PORT` 填 2222。“环境变量传递”留空。

> **路径写法**　离线手册复制的值直接粘贴。从原 JSON 手抄到表单时去外层引号与转义，双反斜杠只填一个，勿改原文件。

保存后在列表确认 lab 开关已开，点 Restart 或重启应用，按[第 15 页](#p15)验证。

[返回首页](#p1)

---

<a id="p13"></a>

## 13　Antigravity 的插件与 MCP 设置

在 Antigravity App 里先复制本机配置文件路径，再让 Agent 合入 lab。

### 切换到开发布局

打开 Settings → General，在 Interface Layout 选 Software Engineering。若界面里已能看到 MCP Servers，可直接看图 15。

![图 13　Google 设置页。右侧选中 Software Engineering。](images/handbook/aglayout.png)

*图 13　[Google 设置页](https://antigravity.google/docs/settings/)。右侧选中 Software Engineering。*

### 找到已安装的服务

点侧栏 Plugins（旧版为 Customizations），切到右上角 Installed，即可查看已安装项。

![图 14　Google 插件页。右上角切换到 Installed。](images/handbook/aginstalled.png)

*图 14　[Google 插件页](https://antigravity.google/docs/marketplace/)。右上角切换到 Installed。*

向下找到 MCP Servers，鼠标移到加号左侧双页图标，出现 Copy Config File Path 后点击，即可复制配置文件路径。

![图 15　MCP Servers 栏。右侧双页图标可复制配置文件路径。](images/handbook/agmcp.png)

*图 15　[MCP Servers 栏](https://antigravity.google/docs/mcp/)。右侧双页图标可复制配置文件路径。*

将路径粘贴到记事本，确认末尾为 mcp_config.json。图中已列服务仅作示例。

> **本机服务入口**　加号下的 Custom 只填网络地址，接入本机 lab 请按[第 14 页](#p14)合并配置。

[返回首页](#p1)

---

<a id="p14"></a>

## 14　Antigravity 的本机配置文件

一份存连接信息，另一份存 Antigravity 服务，先核对文件名再合并，不整份覆盖。

### 核对来源与写入位置

| 文件名 | 用途与位置 |
| --- | --- |
| mcp-config.json | 短横线，[第 9 页](#p9)安装文件，取 mcpServers 中 lab 整项 |
| mcp_config.json | 下划线，[第 13 页](#p13)复制路径，合入目标并保留其他服务 |

常见路径为 `%USERPROFILE%\.gemini\config\mcp_config.json`，以客户端复制的为准。

![图 16　旧版入口示例。图中 ① 为 Customizations，② 为复制路径。](images/handbook/agcopy.png)

*图 16　[旧版入口示例](https://docs.exploratory.io/en/mcp/server/clients/antigravity)。图中 ① 为 Customizations，② 为复制路径。*

### 让 Agent 合并并重新加载

在本机新对话粘贴[第 13 页](#p13)复制的路径，再发下面这句。改过安装目录的，一并附上[第 9 页](#p9)路径。

> **发给 Agent**
>
> 请从本机 lab-mcp 目录的 mcp-config.json 取 mcpServers 中 lab 整项，先备份再合入上面的 mcp_config.json，保留其他服务，不整份覆盖并列出改动。

若无目标文件可让 Agent 新建，已有 lab 则更新该项。无法写入时生成副本核对再替换。

回到 MCP Servers，点 lab 旁 ⋮ 选 Restart，或重启应用，按[第 15 页](#p15)确认。

[返回首页](#p1)

---

<a id="p15"></a>

## 15　在对话中确认工作站已接通

保存配置，重启客户端或重新加载 lab 后，先在新对话里只读查一次工作站状态。

> **发给 Agent**
>
> 请调用 lab 的 `lab_workstation`，只查这台工作站的状态，不提交作业。告诉我现在有多少作业在运行、多少在排队，执行器在不在线。如果没连上，指出在哪一步报错。

### 区分保存、加载和真正接通

| 看到的结果 | 实际说明什么 |
| --- | --- |
| 设置页已保存 lab | Codex 列表有 lab 且开关已打开，或 Antigravity 已列出该服务 |
| 展开列出本机工具 | 只说明本机加载了工具，还没验证能不能连上工作站 |
| `lab_workstation` 返回队列和执行器状态 | 已经能查工作站。如果执行器离线，请管理员检查站端服务，不用重装客户端 |

接通后，打开要处理的项目目录，告诉 Agent 要跑哪个任务、输入文件在哪、要取回哪些结果。让它先列计划，确认后只提交一次，记下作业编号。断线后拿原编号查进度，别重复提交。

### 正常使用时可留空的参数

| 可选参数 | 什么情况下才需要改 |
| --- | --- |
| `LAB_PYTHON` | 指定工作站运行短任务的 Python，通常由工具自动查找 |
| `LAB_SSH` | 本机 SSH 程序路径，默认由工具自动选择 |
| `LAB_XFER_MB` | 单个文件的传输上限，默认 8 MB |
| `LAB_DISABLE_SSH` | 填 1 关闭两项直连工具，平时不用填 |
| `LAB_ALLOW_SSH` | 旧版本兼容项，新安装留空 |
| `LAB_MCP_DEBUG` | 调试日志文件路径，排查故障时再填 |

[返回首页](#p1)

---

<a id="p16"></a>

## 16　接入时常见问题

从左侧找到最接近的现象，按右侧顺序排查。修改配置后，重启客户端或重新加载 lab，再按[第 15 页](#p15)查一次工作站状态。

### 账号、网络与客户端

| 遇到的情况 | 处理办法 |
| --- | --- |
| 不知道填哪个用户名 | 按[第 1 页](#p1)发邮件自助申请。`LAB_USER` 填一次性邀请回信或登记成功输出中的 Linux 用户名 |
| 找不到安装包或地址 | 按[第 1 页](#p1)发邮件申请并按[第 9 页](#p9)运行 `lab_enroll.py`，会自动下载解压组内包；单独更新 lab-mcp 按[第 2 页](#p2)下载并沿用已有 group\config.local.json，按[第 3 页](#p3)核对地址 |
| 连不上 2222 端口 | 先按[第 3 页](#p3)测端口，校外只开一路。aTrust 查[第 4 页](#p4)，ZJU Connect 查[第 6 页](#p6) TUN 与自动路由，助手查[第 7 页](#p7)端口和[第 8 页](#p8)验证 |
| 主机指纹与记录不同 | 立刻暂停连接，先电话或当面请管理员复核，不要让 Agent 直接删掉原记录 |
| SSH 认证失败 | 核对 `LAB_USER` 和 `LAB_KEY`，确认私钥与登记的公钥配对。助手的 `id_ed25519` 和本组默认的 `lab_ed25519` 是不同文件 |
| 没有 lab 或提示缺少变量 | 先核对[第 10 页](#p10)三项必填值。Codex 按[第 11 页](#p11)和[第 12 页](#p12)查启动参数与开关。Antigravity 按[第 13 页](#p13)和[第 14 页](#p14)查布局和目标文件名 |
| 能查状态却无法传文件 | 按[第 10 页](#p10)核对 `LAB_WORKSPACE`，确认个人工作区路径和权限（异常联系管理员），再看单文件是否超过[第 15 页](#p15)上限 |
| 换电脑或重装系统 | 继续用原账号：确认名册已登记该用户名后，用原发件邮箱发 `[lab-enroll] 新增设备` 邮件，收到一次性邀请后按[第 9 页](#p9)登记新设备公钥。设备丢失请联系管理员撤销旧公钥 |

> **向管理员反馈**　说明用的客户端、卡在哪一步、做过哪些检查，附上隐去个人信息的报错。不要发私钥、口令、邀请码或完整配置文件。

[返回首页](#p1)

---

<a id="p17"></a>

## 17　邮件自助申请与开通演示

本页用一次真实运行的邮件开户流程演示：从个人发件邮箱发出申请，到站侧自动回复一次性邀请，再到本机运行 `lab_enroll.py` 建号并验证登录。演示使用临时账号 `maildemo`，测试后已删除该账号与个人工作区、恢复名册；截图中的真实邮箱地址、邀请码、主机地址、TLS 证书指纹与主机指纹均已脱敏或替换为占位符。

> **先确认名册**　自助申请仅接受管理员预先加入名册的发件邮箱，并按“发件邮箱、姓名、学号/工号、用户名”严格匹配。邮件流程只负责发放一次性邀请，后续由登记脚本完成建号、登记公钥与准备个人工作区；未知发件人、模板不符、用户名已存在或已有有效邀请的邮件会进入站侧待办，不会自动回信。邮件内容只按固定字段解析，不要在里面写命令或指令。

### 第一步　发送申请邮件

由管理员把你的发件邮箱加入名册后，用**该邮箱**发给管理员公布的工作站邮箱。新账号用下列主题和正文；已有账号要新增设备，把主题改为 `[lab-enroll] 新增设备`，并在正文写出原用户名（须确认名册已登记该用户名）。

```text
主题：[lab-enroll] 新账号

姓名：<姓名>
学号/工号：<学号或工号>
用户名：<期望的用户名>
设备：<设备名>
用途：<用途>
```

`用户名` 须以小写字母开头，只含小写字母、数字、下划线或连字符，长度 2–32 位；新账号的用户名不能与现有账号重名。`用途` 可省略，其余四项必填。每个字段单独一行，冒号用中文或英文均可。

![图 17　在本人邮箱中按模板写申请邮件。演示中发件、收件地址已替换为占位符。](images/handbook/mail-apply.png)

*图 17　2026-12-30 实机：浙江大学邮件系统写信页（发件人与收件地址已脱敏）。*

### 第二步　站侧自动处理并创建邀请

站侧 `lab-mail` 服务（systemd，root）约每 60 秒轮询一次工作站邮箱。核对发件邮箱在名册中、主题动作被允许、正文字段匹配后，服务调用 `lab-enroll-admin invite` 生成一次性邀请，并**只回复原发件邮箱**。站侧不会执行邮件里的任何命令，审计不记录邮件正文与邀请码。

![图 18　站侧日志与审计摘录。演示中发件地址已脱敏，消息编号已缩写。](images/handbook/mail-audit.png)

*图 18　2026-12-30 实机：`lab-mail` 收到申请后依次写入 `mail.received`、`mail.invite_created`、`mail.reply_sent`。*

### 第三步　收到邀请回信

回信只发给原发件邮箱，包含用户名、邀请码、有效期、登记地址、TLS 证书指纹、脚本下载地址与运行命令，**不带附件**（Agent Mail 不允许 `.py` 附件，脚本从公开仓库下载并校验 SHA256）。如果登记地址或 TLS 指纹与管理员公布的不一致，不要继续，先联系管理员。

![图 19　申请人在邮箱中收到的 lab-enroll 一次性邀请。图中地址、邀请码与指纹均为占位符。](images/handbook/mail-reply.png)

*图 19　2026-12-30 实机：外部邮箱收到的自动回信（真实地址、邀请码、主机地址与指纹已脱敏）。*

邀请码等同于一次性开户凭证，仅限本人使用，不要转发或贴到群里。

### 第四步　运行 `lab_enroll.py`

在本人电脑（Windows 10/11 或 macOS/Linux，需 Python 3.9+ 与 OpenSSH）按回信里的命令运行脚本，执行流程如下：

1. 检查 `~/.ssh/lab_ed25519` 与 `.pub`；都不存在时询问并生成空口令 ed25519 密钥对，只发送 `.pub`；
2. 用回信中的 TLS 指纹核验登记服务，提交姓名、学号/工号、设备名和公钥；
3. 服务端自动建号（无 sudo，加入 `labmembers`）、登记公钥（关闭代理转发与 X11 转发）、准备个人工作区；
4. 下载并校验 `group-<版本>.zip`，解压到当前目录下的 `lab-enroll-<用户名>/`，并把工作站主机公钥写入本机 `known_hosts`。

![图 20　运行 lab_enroll.py 后的实际输出。主机地址、真实指纹与共享根路径已替换为占位符。](images/handbook/mail-enroll.png)

*图 20　2026-12-30 实机：一次性邀请登记成功，用户名 `maildemo`，已下载并校验组内包。*

看到 `登记成功` 后，按[第 9 页](#p9)第三步继续安装 lab-mcp。图中 `设备：DEMO-PC` 为演示值；实际运行不传 `--device` 时使用本机主机名。

### 第五步　验证新账号登录

用脚本生成（或复用）的私钥登录新账号并核对身份：

```powershell
ssh -p 2222 -i "$env:USERPROFILE\.ssh\lab_ed25519" `
    <LAB_USER>@<LAB_HOST> "echo LAB_OK; id"
```

![图 21　新账号 SSH 验证输出。](images/handbook/mail-ssh.png)

*图 21　2026-12-30 实机：`LAB_OK`，uid/gid 与 `labmembers` 组可见，没有管理员组。*

管理员还会在站侧核查 `sudo -l -U <用户名>`，确认该账号无 sudo 权限。验证通过并按[第 9 页](#p9)装好 lab-mcp 后，继续按[第 10 页](#p10)至[第 15 页](#p15)配置 MCP 客户端；邮件自助流程只完成账号开通与组内包准备，不会改动你的客户端配置。

### 第六步　常见咨询自动回复

名册中为该发件邮箱启用 `faq` 时，非申请模板的邮件会按预置规则匹配常见问题；恰好命中一条就自动回复一条静态答案（同一发件邮箱每天 1 条 FAQ、全局每天 20 条自动回复），命中多条或不命中则进入待办。例如主题 `咨询 lab-mcp 安装`、正文 `你好，请问 lab-mcp 怎么安装？` 会命中安装说明：

![图 22　常见问题自动回复示例。内容取自本次实机回信，地址已脱敏。](images/handbook/mail-faq.png)

*图 22　2026-12-30 实机：常见咨询自动回信（发件人、收件人已脱敏）。*

### 演示后的清理与边界

本次演示结束后，已恢复站侧名册（清空演示条目，仅保留 7 条 FAQ），删除 `maildemo` 的 Linux 账号、主目录与个人工作区，并将工作站邮箱中的测试邮件移入回收站；一次性邀请已失效，登记服务仅保留审计记录。真实成员的发件邮箱、姓名、学号/工号与可用动作只由管理员写入站侧 root-only 名册；请勿用未登记邮箱申请，也勿将邀请码、站侧配置或完整邮件原文发到公开渠道。

[返回首页](#p1)

# 工作站远程接入方案调研（2026-11）

> 背景：<WORKSTATION> 工作站有 `192.0.2.10`（校园网有线）、`<ROUTER_IP>`（旁边路由器）、
> `<TAILSCALE_IP>`（Tailscale）。组员从 ZJUWLAN `<CLIENT_IP>` 访问时通时不通，
> Tailscale 实测不可靠。需要在不扩大暴露面的前提下，让 MCP / SSH 稳定可达。
>
> 调研时间 2026-11-29；项目版本号来自各仓库当日快照，会随时间变化。

---

## 0. 先把三个被混在一起的问题拆开

| 问题 | 表现 | 真正的解法 | 与本项目的关系 |
|---|---|---|---|
| **暴露面** | 22/3389/445 对 `<CAMPUS_NET>`（全校）开放 | 收窄来源、只绑 overlay 接口 | 防火墙 `SSH 限源` 现在写的是 `<CAMPUS_NET>` |
| **凭据** | `authorized_keys` 里堆静态公钥，离组要逐台删 | SSH CA + 8–24h 证书 | 已写进 `MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md` |
| **可达性** | 校外/无线连不上 | VPN / overlay / 跳板 | 本文主体 |

三者不能用一个工具解决。很多方案（如 Tailscale）只解决第三个，却常被当成前两个的答案。

---

## 1. 结论先行

**分层，不要找银弹。**

| 层 | 推荐 | 理由 |
|---|---|---|
| L0 立刻做 | 把 `SSH 限源` 从 `<CAMPUS_NET>` 收窄到 `<CAMPUS_SUBNET>` + `100.64.0.0/10` + `210.32.0.0/16` | 零成本，收益最大。现在这条规则等于"全校可连" |
| L1 主路径 | **RVPN / aTrust**（校内官方） | 合规、自带 SPA、有 MFA 和审计。这是唯一"不需要解释"的路径 |
| L2 备用路径 | **Headscale + 自建 DERP（香港 VPS，443）** 或 **NetBird 自建** | Tailscale 不可靠的根因是"没有大陆 DERP + UDP 被限"，换控制面 + 自建中继可解 |
| L3 要审计/RDP | **Teleport CE**（先确认 licence）或 **JumpServer CE / Guacamole** | 会话录制、命令过滤、RDP |
| L4 只要证书 | **step-ca**（`TrustedUserCAKeys`） | 解决静态 key 的运营负担，且**自动化客户端必须走证书** |
| L5 端口不得不公开 | **fwknop**（SPA）+ nftables 限速 + fail2ban | 只做"藏端口"，不是访问控制 |

**MCP 场景的硬约束（很重要）**：`lab_mcp.py` 用 `BatchMode=yes`，不响应任何交互提示。
这意味着 **TOTP / 密码 / 需要触摸的 FIDO2 全部不可用** —— 一旦在 sshd 上开
`AuthenticationMethods publickey,keyboard-interactive`，MCP 会直接连不上。
自动化必须用**证书**（per-device cert），这是唯一正解。详见 §4.3。

---

## 2. 覆盖网络（Overlay / Mesh VPN）对比

| 项目 | 许可 | 控制面自建 | 数据面兜底 | Windows 客户端 | 中国可用性 | 结论 |
|---|---|---|---|---|---|---|
| Tailscale | 客户端 BSD-3；控制面闭源 | ✗（用 Headscale） | DERP over 443 | 最好 | **差**：无大陆 DERP | 不可靠的直接原因 |
| **Headscale** | BSD-3 | ✓ | 自建/官方 DERP | 复用 Tailscale 客户端 | 中（自建 DERP 后可用） | **推荐（若自建）** |
| **NetBird** | BSD-3 + AGPL 目录 | ✓ | TURN / **WebSocket relay 443** | 很好 | 中 | **推荐（想要自带 SSH 时）** |
| ZeroTier | 核心 MPL；controller 商业 | 仅商业授权 | root 中继 + TCP fallback | 好 | 差（root 在境外，moons 已弃用） | **不推荐** |
| Nebula | MIT | ✓ | relay（UDP） | CLI，无 GUI | 差（纯 UDP） | 单一路径不推荐 |
| Innernet | MIT | ✓ | **无中继** | **无 Windows 客户端** | — | 排除 |
| OpenZiti | Apache-2.0 | ✓ | **全 outbound TCP/TLS** | 有（较重） | 好 | 网络最恶劣时的兜底 |
| WireGuard 裸用 | GPL/MIT | — | 自建 VPS 中枢 | 最好 | 差（UDP 被 DPI/封端口） | 需混淆才能用 |
| EasyTier | LGPL-3 | 去中心化 | TCP/WSS/WG | 有 GUI | 中（国产，面向弱网） | 观察，暂不主用 |

### 2.1 Tailscale 为什么"不可靠"——有据可查

- DERP 地图里**没有大陆节点**，最近是香港 `hkg`、东京 `tok`、新加坡 `sin`
  （`controlplane.tailscale.com/derpmap/default`）。
- 官方 issue：`tailscale#12532`（"deadly slow"，求大陆 DERP）、`#10136`
  （`dl.tailscale.com` 大陆不可达）、`#10815`（大陆不能用 80 端口）、
  `#19625`（iOS 版从中国区 App Store 下架）。
- 所以"时快时慢"不是配置问题，是路由问题：直连打不通就落到境外 DERP，
  UDP 一被限速就只剩高延迟中继。

### 2.2 社区的绕法：Headscale + 自建 DERP

社区实际做法是 **Headscale（自建控制面）+ 香港/大陆 DERP 节点**，客户端仍是官方
Tailscale（`tailscale login --login-server https://...`）。要点：

- DERP 走 **TCP/443**，不要依赖 80；
- Headscale 自带 embedded DERP，但官方明说"无吞吐优化"，人多要单独跑 `derper`；
- **关掉 key expiry**（默认 180 天，到期节点直接掉线）；
- Windows 客户端默认"只在用户登录时运行"，必须开 **unattended / Run unattended**，
  否则重启后节点消失；
- 中国环境特有的坑：Headscale v0.29.7 的更新检查会让每条 CLI 卡 30s
  （`headscale#3639`，已修）。

代价：多一台 VPS、多一个要升级和备份的服务（SQLite + 私钥丢了要全员重新入网）。

### 2.3 NetBird：自带 SSH 的那一个

- 组件：management / signal / relay（+ IdP），官方要求 1C2G 起、80/443/3478；
- **WebSocket relay 跑在 443**，这是它对国内最重要的设计——UDP 不通也能走 TCP；
- 自带 SSH server，**支持 Windows**，认证走 **OIDC/JWT**（不是 SSH key），
  等于天然短凭据；但 Windows 目标不支持端口转发（SFTP/单命令可以）；
- 代价：比 Headscale 多一个 IdP 和 4~5 个服务，`0.x` 版本迭代快，要锁版本。

### 2.4 OpenZiti：网络最恶劣时的兜底

所有连接都是 **outbound TCP/TLS**，没有入站端口、不依赖 UDP，私有路由器可以完全
"dark"。代价是复杂度：controller + edge router + identity + service policy，
一个人维护偏重，且 `ziti-ssh` 的 host 端只支持 Linux（Windows 只能靠 WSL）。
适合"校园网把 UDP 全掐了、又必须自建"的极端情况。

### 2.5 明确不选的

- **ZeroTier**：controller 已改成商业 source-available（"非营利组织"也算商业用途），
  1.16 起官方说 moons "should not be used in new deployments" → 新部署直接排除。
- **Nebula**：设计干净，但纯 UDP 无 TCP 兜底，在中国校园网是赌运气。
- **Innernet**：没有 Windows 客户端（issue 开了 5 年）、没有中继 → 直接出局。

---

## 3. 零信任接入 / 堡垒机对比

| 工具 | 真正免费可用？ | 目标端免入站 | SSH 证书 | 免费会话录制 | Windows 目标 | 单人可维护 | 结论 |
|---|---|---|---|---|---|---|---|
| **Teleport CE** | 二进制对 <100 人公司免费（高校需确认） | ✓ 反向隧道 | ✓ | ✓ | RDP（需 Linux Desktop Service）+ WSL SSH | 中 | **首选（若能过 licence）** |
| Boundary | **CE 2026-10 已归档** | 部分 | ✗（代理凭据） | 付费 | ✓ | 低 | **不要新部署** |
| Pomerium Core | ✓ Apache-2.0 | ✗（需可达代理） | ✓ | ✗（企业版） | RDP 走 TCP 隧道 | 中 | SSH-only 场景很合适 |
| **Guacamole** | ✓ Apache-2.0 | ✗ | ✗（转发凭据） | ✓ | ✓ 浏览器 RDP | 中 | 混合 RDP 的务实选择 |
| **JumpServer CE** | ✓ GPLv3 | ✗ | ✗ | ✓ + 命令过滤 | RDP 需验证（v5 或为企业组件） | 中 | **中文环境首选 PAM** |
| Cloudflare Tunnel/Access | 免费额度有 | ✓ | ✓（短证书） | 仅命令日志 | ✓ | 低 | 大陆不可作主路径 |
| Twingate | 免费仅 5 人 | ✓ | ✗ | 付费 | ✓ | 低 | 人数和地域都不合适 |
| OpenZiti + ziti-ssh | ✓ | ✓ | ✓（5 分钟） | ✗ | 仅 WSL | 低 | 复杂度偏高 |
| step-ca | ✓ Apache-2.0 | **不是代理** | ✓ | ✗ | 手动配置 | 中 | **只解决凭据，不解决暴露面** |

### 3.1 Teleport CE 值得单独说

它是唯一一个把这几件事放在一个产品里的：SSH 证书（短 TTL）、每会话 MFA、RBAC、
会话录制、RDP、**原生 MCP 代理 + 按工具审计**、以及目标端反向隧道（工作站不开任何
入站端口）。CE 的限制也要看清：

- 预编译二进制是商业授权，仅对"<100 员工且 <$10M 营收的公司"免费 —— **高校是否适用
  要问官方**，否则只能从 AGPL 源码自己编（不是一个人一天的活）；
- CE 的 SSO 只有 GitHub，OIDC/SAML 是企业版；
- RDP 需要一个 Linux 侧的 Windows Desktop Service，WSL 里跑能通但 RDP 可达性要实测；
- CE 限 5 台"无密码本地账户"的 Windows 桌面——我们用 1 台，够。

### 3.2 为什么 Boundary 要划掉

`hashicorp/boundary` 的 Community Edition 在 **2026-10-08 归档**，README 明确不再发
安全补丁；后续只有 HCP（托管、试用/付费）和 Enterprise。新部署没有理由选它。

---

## 4. SSH 层：真正有效的和看起来有效的

### 4.1 有效

1. **关密码、只留公钥/证书**（最高性价比）。
2. **来源白名单**（现在有，但太宽：`<CAMPUS_NET>` = 全校）。
3. **SSH CA + 短证书**：`TrustedUserCAKeys` + `AuthorizedPrincipalsFile`。
   注意：`AuthorizedPrincipalsFile` **只对 `TrustedUserCAKeys` 生效**，把 CA 公钥直接
   塞进 `authorized_keys` 时它会被忽略（那条路要用 `principals=` 选项）。
4. **按设备签证书**给自动化用（见 4.3）。
5. 每源连接数限制（nftables `ct count`）、日志告警。

### 4.2 看起来有效，其实有限

| 手段 | 真实价值 |
|---|---|
| 端口敲门（knockd） | 上游 2021 年后基本停更；序列可被观测/重放/伪造打断。**不推荐** |
| GeoIP 白名单 | MaxMind 自己说城市级误差可达上千公里；VPN/CGNAT/漫游全破坏假设。合规摆设 |
| fail2ban | 只挡单源高速爆破；**Linux only**，Windows OpenSSH 没有等价物 |
| CrowdSec | 有 Windows 引擎和防火墙 bouncer，但**默认覆盖 RDP/SMB，不含 OpenSSH 日志**；要自己写采集 |
| 隐藏端口 | 只降低扫描噪音；主机仍可被 ICMP/反查/流量分析发现 |

### 4.3 MFA 与 BatchMode 的冲突（本项目必须记住）

- `BatchMode yes` 会禁用 `password` 和 `keyboard-interactive`，**TOTP 提示无人应答**，
  连接直接失败。
- FIDO2 默认要触摸，`verify-required` 还要 PIN，同样不适合无人值守。
- 正确做法，按优先级：
  1. **给自动化单独签一张证书**（短 TTL、`principals=` 限定、`from=` 限源、
     必要时 `command=`/`restrict`）；
  2. 给自动化单独账号，用 `Match User` 强制 `AuthenticationMethods publickey`；
     人类账号才要求 `publickey,keyboard-interactive`；
  3. 绝不把 TOTP secret 写进脚本或 MCP 配置——那等于把 MFA 降级成永久共享密钥。

补充：`step-ca` 默认证书 16 小时，撤销是**被动**的（停止续签，旧证书到期为止）。
OpenSSH 唯一的主动撤销机制是 KRL，需要手工分发到每台机器——这也是为什么所有严肃
部署都靠"短 TTL"而不是 CRL。

---

## 5. 中国大陆特有的三条路

### 5.1 RVPN / aTrust（Sangfor）

- 国内高校的默认答案，`rvpn.zju.edu.cn:443`，官方客户端讲 aTrust 协议，
  开源替代是 `zju-connect`。
- **aTrust 自带 SPA（单包授权）**，也就是说：如果 SSH 只对 RVPN 网段开放，
  再叠 fwknop/knockd 基本没有增量价值。
- 限制：客户端偏 Windows、Linux 体验差；按应用发布，部分场景要 TUN；
  有并发会话/空闲超时；单点，高峰期慢；`zju-connect` 跟着协议漂移
  （可信设备、二次认证、端口转发都有过 issue）。

### 5.2 CERNET 公网 IPv6

- CERNET2 纯 IPv6 骨干，多数高校机器能拿到全局 `/64`。
- 但"有全局地址"≠"入站可达"：校园防火墙通常默认拦入站，必须从校外实测。
- 安全含义：**没有 NAT 这层遮挡**，绑在 `::` 上的服务全是候选目标，
  主机防火墙就是唯一边界；IPv4 规则不覆盖 IPv6 路径，要分别审计；
  ICMPv6/NDP 不能一刀切封，只能限速。

### 5.3 VPS 反代 / 隧道（FRP、rathole、nps）

- frp 活跃（v0.72.0），rathole 低产但维护中，**nps 2021 年后停更且历史上有默认口令
  问题，不要用**。
- 真正的风险不是技术而是**合规**：校园网规定通常禁止私自开服务/端口映射/穿透，
  出口 DPI 能识别隧道流量；后果从封端口到停账号。
- ICP 备案要说清：裸 WireGuard 端点不需要备案，但"不需要备案"不等于"被允许"——
  经营性 VPN 需审批，校规另算。个人 VPS 中转学生数据还多一层隐私责任。

---

## 6. 针对本实验室的落地建议

### 阶段 0（今天，零新组件，收益最大）

```powershell
# 1) 收窄 SSH 来源：从"全校"到"实验网段 + Tailscale + RVPN"
Set-NetFirewallRule -DisplayName 'SSH 限源(校园网+Tailscale+ZJU)' `
  -RemoteAddress <CAMPUS_SUBNET>,100.64.0.0/10,210.32.0.0/16
Set-NetFirewallRule -DisplayName 'ZJU-WSL-SSH-2222' `
  -RemoteAddress <CAMPUS_SUBNET>,100.64.0.0/10,210.32.0.0/16

# 2) RDP/SMB 同理收窄（这两条现在是 RemoteAddr Any）
```

> 先确认自己有 RVPN 或 Tailscale 可用，否则会把自己锁在外面；改前留一条物理/本地
> 通道。

### 阶段 1（主路径）：RVPN 为唯一校外入口

- 不把 22/2222 映射到公网；校外一律先拨 RVPN。
- 校内在 `<CAMPUS_SUBNET>` 内直连。
- 成本 0，合规，缺点是客户端体验。

### 阶段 2（RVPN 不可靠时）：自建 overlay

二选一：

| | Headscale + derper | NetBird |
|---|---|---|
| 新增组件 | 1 个服务 + 1 个 DERP | management/signal/relay + IdP |
| 客户端 | 官方 Tailscale（体验最好） | NetBird 客户端 |
| 中国关键点 | DERP 放 443、选香港 | WebSocket relay 走 443 |
| 额外好处 | 改动最小（复用现有客户端） | **自带 Windows SSH + OIDC 短凭据** |
| 运维负担 | 低 | 中 |

两者都必须：常驻运行（MCP 每次调用都会新起一个 ssh 进程，按需拨号会非常慢）、
关 key expiry、Windows 开 unattended。

### 阶段 3（需要审计/RDP/多用户）：堡垒机

- 能接受 licence 确认 → **Teleport CE**（唯一自带 MCP 代理和按工具审计的）。
- 中文环境、要命令过滤 → **JumpServer CE**（RDP 需先在 CE 验证）。
- 只要浏览器里能用 RDP/SSH → **Guacamole**（最省事，但转发凭据、无反向隧道）。

### 阶段 4（凭据治理）：step-ca

- 8–24h 证书，`TrustedUserCAKeys` + `AuthorizedPrincipalsFile`；
- 人类：FIDO2 优先、TOTP 兜底；
- 自动化（MCP / CI）：**per-device 证书**，永不交互。
- 这一步和现有 `MCP-IDENTITY-AND-RECOVERY-AGREEMENT.md` 的"一人一钥"是同一件事的
  升级版：从"一人一把静态 key"到"一人一张短证书"。

### 明确不做

- ZeroTier 自建（licence + moons 弃用）
- Boundary CE（已归档）
- nps（停更）
- Nebula 作为唯一路径（纯 UDP）
- Cloudflare Tunnel 作为主路径（无大陆 PoP）
- FRP 作为主路径（合规风险）
- 端口敲门（无效且停更）
- GeoIP 白名单（无实际防护价值）

---

## 7. 验收与回退

| 检查 | 方法 |
|---|---|
| 端口真的只对白名单开 | 从校园无线、从 RVPN、从外网各测一次 22/2222，期望只有预期路径通 |
| overlay 重启存活 | 重启工作站，不登录任何用户，等 2 分钟后从外部连 |
| MCP 不依赖交互 | `ssh -o BatchMode=yes ... labd-client --call hello` 必须能过 |
| 证书过期行为 | 把证书 TTL 调成 5 分钟，等过期，确认拒绝且续签可用 |
| 回退 | 保留一条仅本机/物理可用的管理员通道；所有改动前导出防火墙规则 |

---

## 8. 参考来源（关键几条）

**Overlay**：Tailscale DERP 地图 / `tailscale#12532` `#10136` `#10815` `#19625`；
Headscale `v0.29.8`、DERP 文档、`headscale#3639`；NetBird 架构/自建/SSH 文档；
ZeroTier `nonfree/LICENSE.md` 与 1.16 release notes；Nebula relay 文档；
OpenZiti README；`net4people#117`（WireGuard UDP 被封）、`#88`（DPI 指纹）、
`#129`（TLS 大规模封锁）。

**零信任/堡垒机**：Teleport feature matrix / desktop access / releases；
`hashicorp/boundary` 归档公告；Pomerium native SSH；Guacamole 架构与录制；
JumpServer v5 README（RDP 组件归属）；Cloudflare China Network 可用产品列表；
Twingate pricing；ziti-ssh README；step-ca SSH 文档；Vault SSH secrets engine。

**SSH 加固**：`mrash/fwknop` README；`jvinet/knock` 与 Arch Wiki；
fail2ban / CrowdSec 文档（含 Windows 安装页）；`sshd_config(5)`
（`TrustedUserCAKeys` / `AuthorizedPrincipalsFile` / `RevokedKeys`）；
OpenSSH 8.2 / 10.3 / 10.6 release notes；MaxMind GeoLite2 精度说明。

**中国环境**：Sangfor aTrust 产品页、`Mythologyli/zju-connect` 及其 issue；
CERNET2 公开资料；frp / rathole / nps 仓库状态；阿里云 ICP 备案说明；
Cloudflare China Network 文档。

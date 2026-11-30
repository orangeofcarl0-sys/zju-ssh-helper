#!/usr/bin/env bash
# Install labd + client + TCP bridge into WSL.
#
# Run as root:
#   sudo -n bash deploy/install-wsl.sh --labexec-pubkey /path/to/labrunner.pub
#
# Idempotent.  Does NOT touch /etc/sudoers.d (use harden-sudoers.sh).
#
# Portability: every machine-specific value is a flag.  On a second workstation
# pass --admin-user / --lab-root / --python-base / --python-envs / --matlab
# (see deploy/README.md).  Use --dry-run to print the resulting config first.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX=/opt/lab
PUBKEY=""
ADMIN_USER="${SUDO_USER:-$(id -un)}"
LAB_ROOT="/mnt/lab-data"
LAB_ROOT_WINDOWS='D:\lab-data'
LAB_HOME_WIN='C:\ProgramData\lab'
PY_BASE='D:\Python\python.exe'
PY_ENVS='C:\Users\Public\.conda\envs'
MATLAB='C:\Program Files\MATLAB\R2024b\bin\matlab.exe'
FORCE_CONFIG=0
ENSURE_GROUP=0
ENABLE_SSHD=0
HARDEN=-1          # -1=保持现状, 1=安装/刷新 drop-in, 0=移除
DRY_RUN=0

usage() {
    cat <<'EOF'
用法: install-wsl.sh [选项]
  --labexec-pubkey <file>  Windows 执行器的公钥（可选）
  --admin-user <name>      管理员账户名，uid 由 id -u 解析（默认 sudo 调用者）
  --lab-root <path>        共享数据根目录（WSL 视角，默认 /mnt/lab-data）
  --lab-root-windows <p>   同一数据根的 Windows 路径（默认 D:\lab-data）
  --python-base <winpath>  Windows python.exe（默认 D:\Python\python.exe）
  --python-envs <winpath>  conda envs 目录（默认 C:\Users\Public\.conda\envs）
  --matlab <winpath>       MATLAB 可执行文件
  --force-config           覆盖已有 /opt/lab/etc/labd.json（默认保留）
  --ensure-group           不存在时创建 labusers 组
  --enable-sshd            systemctl enable --now ssh
  --harden                 安装/刷新 systemd 沙箱 drop-in（可随时 --no-harden 移除）
  --no-harden              移除沙箱 drop-in（不带则保持现状）
  --dry-run                只打印将要写入的配置与动作，不改系统
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --labexec-pubkey) PUBKEY="${2:-}"; shift 2 ;;
        --admin-user)     ADMIN_USER="${2:-}"; shift 2 ;;
        --lab-root)       LAB_ROOT="${2:-}"; shift 2 ;;
        --lab-root-windows) LAB_ROOT_WINDOWS="${2:-}"; shift 2 ;;
        --python-base)    PY_BASE="${2:-}"; shift 2 ;;
        --python-envs)    PY_ENVS="${2:-}"; shift 2 ;;
        --matlab)         MATLAB="${2:-}"; shift 2 ;;
        --force-config)   FORCE_CONFIG=1; shift ;;
        --ensure-group)   ENSURE_GROUP=1; shift ;;
        --enable-sshd)    ENABLE_SSHD=1; shift ;;
        --harden)         HARDEN=1; shift ;;
        --no-harden)      HARDEN=0; shift ;;
        --dry-run)        DRY_RUN=1; shift ;;
        -h|--help)        usage; exit 0 ;;
        *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    esac
done

if [ "$DRY_RUN" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
    echo "需要 root（或加 --dry-run 先看配置）" >&2; exit 1
fi
[ -d "$SRC/labd" ] || { echo "源码不完整: $SRC" >&2; exit 1; }

ADMIN_UID="$(id -u "$ADMIN_USER" 2>/dev/null || true)"
if [ -z "$ADMIN_UID" ]; then
    echo "找不到账户 $ADMIN_USER（用 --admin-user 指定本机管理员）" >&2; exit 1
fi

run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '[dry] %s\n' "$*"
    else
        "$@"
    fi
}

json_escape() {
    # Windows paths are full of backslashes; JSON needs them doubled.
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

render_config() {
    cat <<EOF
{
  "db": "/var/lib/labd/labd.db",
  "socket": "/run/labd/labd.sock",
  "log_dir": "/var/log/labd",
  "lab_root": "$(json_escape "$LAB_ROOT")",
  "lab_root_windows": "$(json_escape "$LAB_ROOT_WINDOWS")",
  "public_root": "$(json_escape "$LAB_ROOT")/Public",
  "admin_uid": $ADMIN_UID,
  "executor_name": "labexec",
  "capacity": {"cpu_slots": 28, "gpu_slots": 1, "max_jobs": 1},
  "python": {
    "base": "$(json_escape "$PY_BASE")",
    "envs": "$(json_escape "$PY_ENVS")"
  },
  "matlab": "$(json_escape "$MATLAB")",
  "policy": {
    "allowed_roots": [
      "$(json_escape "$LAB_ROOT_WINDOWS")",
      "$(json_escape "$LAB_HOME_WIN")",
      "$(json_escape "$LAB_ROOT")",
      "/tmp"
    ]
  },
  "retention": {"jobs_days": 30, "events_days": 14, "keep_last": 200}
}
EOF
}

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry] admin_user=$ADMIN_USER uid=$ADMIN_UID"
    echo "[dry] labd.json 将写为："
    render_config
    echo "[dry] 其余动作：install -d /opt/lab /var/lib/labd /var/log/labd；"
    echo "[dry]   cp -a labd → /opt/lab/lib/labd && chown -R root:root && chmod -R go-w；"
    echo "[dry]   install bin/* → /opt/lab/bin；写 labd.service / labd-exec-tcp.service 并 restart；"
    [ "$ENSURE_GROUP" -eq 1 ] && echo "[dry]   groupadd labusers（若不存在）"
    [ "$ENABLE_SSHD" -eq 1 ] && echo "[dry]   systemctl enable --now ssh"
    if [ "$HARDEN" -eq 1 ]; then
        echo "[dry]   写 /etc/systemd/system/labd.service.d/90-hardening.conf"
    elif [ "$HARDEN" -eq 0 ]; then
        echo "[dry]   删除 /etc/systemd/system/labd.service.d/90-hardening.conf"
    else
        echo "[dry]   沙箱 drop-in：保持现状（用 --harden/--no-harden 显式切换）"
    fi
    exit 0
fi

install -d -m 0755 "$PREFIX" "$PREFIX/bin" "$PREFIX/lib" "$PREFIX/etc"
install -d -m 0700 /var/lib/labd /var/log/labd

rm -rf "$PREFIX/lib/labd"
cp -a "$SRC/labd" "$PREFIX/lib/labd"
find "$PREFIX/lib/labd" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
# labd runs as root: the installed library must not stay owned by (or writable to)
# the account that happened to run the installer.
chown -R root:root "$PREFIX/lib/labd"
chmod -R go-w "$PREFIX/lib/labd"

for f in labd labd-client labd-exec-bridge labd-exec-tcp labctl; do
    install -m 0755 "$SRC/bin/$f" "$PREFIX/bin/$f"
done
chown root:root "$PREFIX/bin"/* 2>/dev/null || true
chmod go-w "$PREFIX/bin"/* 2>/dev/null || true

# Optional: members group and sshd are prerequisites for member access, but a
# re-run on the existing workstation must not create surprises.
if [ "$ENSURE_GROUP" -eq 1 ]; then
    if ! getent group labusers >/dev/null 2>&1; then
        groupadd labusers
        echo "[i] created group labusers"
    fi
fi
if [ "$ENABLE_SSHD" -eq 1 ]; then
    systemctl enable --now ssh 2>/dev/null || systemctl enable --now sshd
    echo "[i] sshd enabled"
fi

# labexec system account (forced-command target for the Windows executor).
if ! id labexec >/dev/null 2>&1; then
    useradd -r -m -d /var/lib/labexec -s /bin/bash labexec
    echo "[i] created labexec (uid $(id -u labexec))"
fi
install -d -m 0700 -o labexec -g labexec /var/lib/labexec/.ssh
if [ -n "$PUBKEY" ]; then
    [ -f "$PUBKEY" ] || { echo "公钥文件不存在: $PUBKEY" >&2; exit 1; }
    # 一个文件里只应有一把 key；先校验再写，避免把多行拼成一行废 key。
    if [ "$(grep -c '^ssh-' "$PUBKEY" || true)" -ne 1 ]; then
        echo "公钥文件应恰好包含一行 ssh-ed25519 ...：$PUBKEY" >&2; exit 1
    fi
    KEYLINE="$(grep '^ssh-' "$PUBKEY" | head -1)"
    if [ -f /var/lib/labexec/.ssh/authorized_keys ]; then
        cp -a /var/lib/labexec/.ssh/authorized_keys \
              "/var/lib/labexec/.ssh/authorized_keys.bak-$(date +%Y%m%d%H%M%S)"
    fi
    cat > /var/lib/labexec/.ssh/authorized_keys <<EOF
no-agent-forwarding,no-pty,no-X11-forwarding,command="/bin/false" $KEYLINE
EOF
    chown labexec:labexec /var/lib/labexec/.ssh/authorized_keys
    chmod 0600 /var/lib/labexec/.ssh/authorized_keys
    echo "[i] installed labexec authorized_keys"
else
    # 这里以前无条件警告"执行器暂时无法连接"，即使 key 早就登记过——会让操作者
    # 以为安装缺了一步。只有 authorized_keys 为空时才是真的有问题。
    if [ -s /var/lib/labexec/.ssh/authorized_keys ]; then
        echo "[i] keeping existing labexec authorized_keys（未传 --labexec-pubkey）"
    else
        echo "[!] 未提供 --labexec-pubkey 且 authorized_keys 为空；Windows 执行器暂时无法连接"
    fi
fi

# Config: keep existing values unless --force-config.
if [ "$FORCE_CONFIG" -eq 1 ] || [ ! -f "$PREFIX/etc/labd.json" ]; then
    if [ -f "$PREFIX/etc/labd.json" ]; then
        cp -a "$PREFIX/etc/labd.json" "$PREFIX/etc/labd.json.bak-$(date +%Y%m%d%H%M%S)"
    fi
    render_config > "$PREFIX/etc/labd.json"
    chmod 0644 "$PREFIX/etc/labd.json"
    echo "[i] wrote $PREFIX/etc/labd.json (admin_uid=$ADMIN_UID, lab_root=$LAB_ROOT)"
else
    echo "[i] kept existing $PREFIX/etc/labd.json (use --force-config to rewrite)"
fi

install -m 0644 "$SRC/deploy/labd.service" /etc/systemd/system/labd.service
install -m 0644 "$SRC/deploy/labd-exec-tcp.service" /etc/systemd/system/labd-exec-tcp.service

# Hardening is a removable drop-in, not part of the main unit: rollback is a
# single rm instead of restoring a whole file.
DROPIN_DIR=/etc/systemd/system/labd.service.d
DROPIN="$DROPIN_DIR/90-hardening.conf"
if [ "$HARDEN" -eq 1 ]; then
    install -d -m 0755 "$DROPIN_DIR"
    if [ -f "$DROPIN" ] && ! cmp -s "$SRC/deploy/labd-hardening.conf" "$DROPIN"; then
        cp -a "$DROPIN" "$DROPIN.bak-$(date +%Y%m%d%H%M%S)"
    fi
    install -m 0644 "$SRC/deploy/labd-hardening.conf" "$DROPIN"
    echo "[i] installed hardening drop-in $DROPIN"
elif [ "$HARDEN" -eq 0 ]; then
    rm -f "$DROPIN"
    echo "[i] removed hardening drop-in (if any)"
else
    echo "[i] hardening drop-in untouched（用 --harden / --no-harden 显式切换）"
fi

systemctl daemon-reload
systemctl enable labd.service labd-exec-tcp.service

# Restart both even if the first fails, then report: with `set -e` an early
# abort used to leave the TCP bridge down with no diagnosis.
FAILED=0
systemctl restart labd.service || FAILED=1
systemctl restart labd-exec-tcp.service || FAILED=1
sleep 1
systemctl --no-pager --lines=5 status labd.service || true
systemctl --no-pager --lines=5 status labd-exec-tcp.service || true
if [ "$FAILED" -ne 0 ]; then
    echo "[!] 服务重启失败——看上面的 status/journalctl -u labd" >&2
    exit 1
fi

echo
echo "下一步："
echo "  1) 确认 /run/labd/labd.sock 存在，且 labd 日志无错误。"
echo "  2) Windows 侧 install-labexec.ps1 生成 labrunner key 后，把 .pub 传回并重跑本脚本 --labexec-pubkey。"
echo "  3) 应用 sudo 收窄：sudo -n bash deploy/harden-sudoers.sh"
echo "  4) 一人一钥（P2 未实现）：当前用 usermod -aG labusers + 手工追加 authorized_keys。"

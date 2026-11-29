#!/usr/bin/env bash
# Install labd + client + TCP bridge into WSL.
#
# Run as root:
#   sudo -n bash deploy/install-wsl.sh --labexec-pubkey /path/to/labrunner.pub
#
# Idempotent.  Does NOT touch /etc/sudoers.d (use harden-sudoers.sh).
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX=/opt/lab
PUBKEY=""

while [ $# -gt 0 ]; do
    case "$1" in
        --labexec-pubkey) PUBKEY="${2:-}"; shift 2 ;;
        *) echo "未知参数: $1" >&2; exit 2 ;;
    esac
done

[ "$(id -u)" -eq 0 ] || { echo "需要 root" >&2; exit 1; }
[ -d "$SRC/labd" ] || { echo "源码不完整: $SRC" >&2; exit 1; }

install -d -m 0755 "$PREFIX" "$PREFIX/bin" "$PREFIX/lib" "$PREFIX/etc"
install -d -m 0700 /var/lib/labd /var/log/labd

rm -rf "$PREFIX/lib/labd"
cp -a "$SRC/labd" "$PREFIX/lib/labd"
find "$PREFIX/lib/labd" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true

for f in labd labd-client labd-exec-bridge labd-exec-tcp labctl; do
    install -m 0755 "$SRC/bin/$f" "$PREFIX/bin/$f"
done

# labexec system account (forced-command target for the Windows executor).
if ! id labexec >/dev/null 2>&1; then
    useradd -r -m -d /var/lib/labexec -s /bin/bash labexec
    echo "[i] created labexec (uid $(id -u labexec))"
fi
install -d -m 0700 -o labexec -g labexec /var/lib/labexec/.ssh
if [ -n "$PUBKEY" ]; then
    [ -f "$PUBKEY" ] || { echo "公钥文件不存在: $PUBKEY" >&2; exit 1; }
    KEYLINE="$(tr -d '\r\n' < "$PUBKEY")"
    cat > /var/lib/labexec/.ssh/authorized_keys <<EOF
no-agent-forwarding,no-pty,no-X11-forwarding,command="/bin/false" $KEYLINE
EOF
    chown labexec:labexec /var/lib/labexec/.ssh/authorized_keys
    chmod 0600 /var/lib/labexec/.ssh/authorized_keys
    echo "[i] installed labexec authorized_keys"
else
    echo "[!] 未提供 --labexec-pubkey；Windows 执行器暂时无法连接"
fi

# Config: keep existing values if present.
if [ ! -f "$PREFIX/etc/labd.json" ]; then
    cat > "$PREFIX/etc/labd.json" <<'EOF'
{
  "db": "/var/lib/labd/labd.db",
  "socket": "/run/labd/labd.sock",
  "log_dir": "/var/log/labd",
  "lab_root": "/mnt/d/lab-data",
  "public_root": "/mnt/d/lab-data/Public",
  "admin_uid": 1000,
  "executor_name": "labexec",
  "capacity": {"cpu_slots": 28, "gpu_slots": 1, "max_jobs": 1},
  "python": {
    "base": "D:\\ProgramData\\anaconda3\\python.exe",
    "envs": "C:\\Users\\a\\.conda\\envs"
  },
  "matlab": "D:\\Program Files\\Matlab\\bin\\matlab.exe"
}
EOF
    chmod 0644 "$PREFIX/etc/labd.json"
    echo "[i] wrote $PREFIX/etc/labd.json"
fi

install -m 0644 "$SRC/deploy/labd.service" /etc/systemd/system/labd.service
install -m 0644 "$SRC/deploy/labd-exec-tcp.service" /etc/systemd/system/labd-exec-tcp.service
systemctl daemon-reload
systemctl enable labd.service labd-exec-tcp.service
systemctl restart labd.service
systemctl restart labd-exec-tcp.service
sleep 1
systemctl --no-pager --lines=5 status labd.service || true
systemctl --no-pager --lines=5 status labd-exec-tcp.service || true

echo
echo "下一步："
echo "  1) 确认 /run/labd/labd.sock 存在，且 labd 日志无错误。"
echo "  2) Windows 侧 install-labexec.ps1 生成 labrunner key 后，把 .pub 传回并重跑本脚本 --labexec-pubkey。"
echo "  3) 应用 sudo 收窄：sudo -n bash deploy/harden-sudoers.sh"
echo "  4) 一人一钥：sudo -n $PREFIX/bin/lab-users --set-key <user> <pub>（P2 实现）"

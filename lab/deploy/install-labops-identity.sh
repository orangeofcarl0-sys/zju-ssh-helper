#!/usr/bin/env bash
# install-labops-identity.sh — create the WSL `labops` service identity used by
# the Windows labops host to reach labd through the forced `labops-bridge`.
#
# Run as root in WSL:
#   sudo bash lab/deploy/install-labops-identity.sh --pubkey /path/to/labops_ed25519.pub
#
# Idempotent. It does NOT grant sudo, does NOT touch labrunner/labexec keys,
# and only adds `labops` to labd's operator_users list.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PREFIX=/opt/lab
LABOPS_USER=labops
PUBKEY=""
LABD_CONFIG=/opt/lab/etc/labd.json
RESTART=0
DRY_RUN=0

usage() {
    cat <<'EOF'
用法: install-labops-identity.sh --pubkey <labops_ed25519.pub> [选项]
  --user <name>        服务账户名（默认 labops）
  --prefix <path>      安装前缀（默认 /opt/lab）
  --labd-config <path> labd 配置（默认 /opt/lab/etc/labd.json）
  --restart            修改配置后 systemctl restart labd
  --dry-run            只打印动作
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --pubkey) PUBKEY="${2:-}"; shift 2 ;;
        --user) LABOPS_USER="${2:-}"; shift 2 ;;
        --prefix) PREFIX="${2:-}"; shift 2 ;;
        --labd-config) LABD_CONFIG="${2:-}"; shift 2 ;;
        --restart) RESTART=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    esac
done

[ -n "$PUBKEY" ] || { echo "缺少 --pubkey" >&2; exit 2; }
[ -f "$PUBKEY" ] || { echo "公钥不存在: $PUBKEY" >&2; exit 2; }
[ -f "$SRC/bin/labops-bridge" ] || { echo "缺少源码 bin/labops-bridge" >&2; exit 2; }

run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] $*"
    else
        "$@"
    fi
}

if [ "$DRY_RUN" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
    echo "需要 root（或加 --dry-run）" >&2
    exit 1
fi

HOME_DIR="/home/$LABOPS_USER"
if ! id "$LABOPS_USER" >/dev/null 2>&1; then
    run useradd -m -s /bin/bash "$LABOPS_USER"
fi
if getent group labmembers >/dev/null 2>&1; then
    run usermod -aG labmembers "$LABOPS_USER"
elif getent group labusers >/dev/null 2>&1; then
    run usermod -aG labusers "$LABOPS_USER"
fi

run install -m 0755 "$SRC/bin/labops-bridge" "$PREFIX/bin/labops-bridge"
run install -d -m 0700 -o "$LABOPS_USER" -g "$LABOPS_USER" "$HOME_DIR/.ssh"
AUTH="$HOME_DIR/.ssh/authorized_keys"
KEY="$(tr -d '\r\n' < "$PUBKEY")"
LINE="command=\"$PREFIX/bin/labops-bridge\",no-port-forwarding,no-agent-forwarding,no-X11-forwarding $KEY"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] authorized_keys += $LINE"
else
    touch "$AUTH"
    if ! grep -Fq "$KEY" "$AUTH"; then
        printf '%s\n' "$LINE" >> "$AUTH"
    fi
    chown "$LABOPS_USER:$LABOPS_USER" "$AUTH"
    chmod 0600 "$AUTH"
fi

if [ -f "$LABD_CONFIG" ]; then
    backup="$LABD_CONFIG.bak-labops-$(date +%Y%m%d-%H%M%S)"
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] backup $LABD_CONFIG -> $backup"
        echo "[dry-run] add $LABOPS_USER to operator_users"
    else
        cp -a "$LABD_CONFIG" "$backup"
        python3 - "$LABD_CONFIG" "$LABOPS_USER" <<'PY'
import json, sys
path, user = sys.argv[1], sys.argv[2]
with open(path, encoding="utf-8") as f:
    data = json.load(f)
users = data.get("operator_users")
if not isinstance(users, list):
    users = []
if user not in users:
    users.append(user)
data["operator_users"] = users
with open(path, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
    f.write("\n")
print("operator_users:", users)
PY
        echo "[i] labd config backed up: $backup"
    fi
else
    echo "[!] labd 配置不存在: $LABD_CONFIG（跳过 operator_users）" >&2
fi

UID_VALUE="$(id -u "$LABOPS_USER" 2>/dev/null || echo "")"
echo "{\"ok\":true,\"user\":\"$LABOPS_USER\",\"uid\":\"$UID_VALUE\",\"dry_run\":$DRY_RUN}"
if [ "$RESTART" -eq 1 ]; then
    run systemctl restart labd
    echo "[i] labd restarted"
fi

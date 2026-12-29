#!/usr/bin/env bash
# install-enroll.sh — install/refresh the lab-enroll self-service enrollment service.
#
# Run as root in WSL:
#   sudo bash lab/deploy/install-enroll.sh \
#     --package /path/to/group-0.6.1.zip \
#     --lab-host <LAB_HOST> \
#     --workspace-linux '<DATA_ROOT>' \
#     --workspace-windows '<DATA_ROOT_WIN>'
#
# Idempotent. Generates a self-signed TLS certificate on first run (its SHA256
# fingerprint is what the admin puts in the invite message) and installs the
# systemd unit. It does NOT change Windows firewall; allow the TCP port before
# inviting members (see README).
set -euo pipefail

REPO_SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SRC="$REPO_SRC/lab/enroll"
PREFIX=/opt/lab
CONFIG=/etc/lab/enroll.json
TLS_DIR=/etc/lab/enroll/tls
TLS_CERT="$TLS_DIR/cert.pem"
TLS_KEY="$TLS_DIR/key.pem"
SERVICE_NAME=lab-enroll
SERVICE_SRC="$REPO_SRC/lab/deploy/lab-enroll.service"

PORT=8787
BIND=0.0.0.0
LAB_HOST=""
SSH_PORT=2222
WORKSPACE_LINUX=""
WORKSPACE_WINDOWS=""
PKG_SRC=""
PKG_DEST=""
MEMBER_GROUP="labmembers"
HOST_PUBKEY=/etc/ssh/ssh_host_ed25519_key.pub
FORCE_CONFIG=0
REGEN_TLS=0
DRY_RUN=0

usage() {
    cat <<'EOF'
用法: install-enroll.sh [选项]
  --package <file>        组内包（group-*.zip）路径；用于复制到服务器 package_path
  --lab-host <host>       工作站对外地址（写入邀请地址与 TLS 证书 SAN）
  --ssh-port <n>          工作站 SSH 端口（默认 2222）
  --port <n>              lab-enroll HTTPS 端口（默认 8787）
  --bind <addr>           监听地址（默认 0.0.0.0；仅本机测试可 127.0.0.1）
  --workspace-linux <p>   成员工作区根目录（WSL，如 <DATA_ROOT>）
  --workspace-windows <p> 同一目录的 Windows 路径（如 <DATA_ROOT_WIN>）
  --member-group <name>   成员组（默认 labmembers；无 sudo）
  --host-pubkey <file>    sshd ed25519 主机公钥（默认 /etc/ssh/ssh_host_ed25519_key.pub）
  --prefix <path>         安装前缀（默认 /opt/lab）
  --config <path>         配置文件（默认 /etc/lab/enroll.json）
  --package-dest <path>   服务器上的安装包路径（默认 <prefix>/enroll/group-<ver>.zip）
  --force-config          覆盖已存在的配置文件
  --regen-tls             重新生成 TLS 证书（旧指纹作废，需重新发邀请）
  --dry-run               只打印动作，不改系统
  -h, --help
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --package)           PKG_SRC="${2:-}"; shift 2 ;;
        --lab-host)          LAB_HOST="${2:-}"; shift 2 ;;
        --ssh-port)          SSH_PORT="${2:-}"; shift 2 ;;
        --port)              PORT="${2:-}"; shift 2 ;;
        --bind)              BIND="${2:-}"; shift 2 ;;
        --workspace-linux)   WORKSPACE_LINUX="${2:-}"; shift 2 ;;
        --workspace-windows) WORKSPACE_WINDOWS="${2:-}"; shift 2 ;;
        --member-group)      MEMBER_GROUP="${2:-}"; shift 2 ;;
        --host-pubkey)       HOST_PUBKEY="${2:-}"; shift 2 ;;
        --prefix)            PREFIX="${2:-}"; shift 2 ;;
        --config)            CONFIG="${2:-}"; shift 2 ;;
        --package-dest)      PKG_DEST="${2:-}"; shift 2 ;;
        --force-config)      FORCE_CONFIG=1; shift ;;
        --regen-tls)         REGEN_TLS=1; shift ;;
        --dry-run)           DRY_RUN=1; shift ;;
        -h|--help)           usage; exit 0 ;;
        *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    esac
done

run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] $*"
    else
        "$@"
    fi
}

if [ "$DRY_RUN" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
    echo "需要 root（或加 --dry-run 先看动作）" >&2
    exit 1
fi
[ -d "$SRC" ] || { echo "源码不完整：$SRC" >&2; exit 1; }
[ -f "$SERVICE_SRC" ] || { echo "缺少 $SERVICE_SRC" >&2; exit 1; }
python3 - <<'PY' || { echo "需要 Python 3.9+" >&2; exit 1; }
import sys
assert sys.version_info >= (3, 9)
PY

TLS_DIR="$(dirname "$TLS_CERT")"
NEW_CONFIG=0
if [ ! -f "$CONFIG" ] || [ "$FORCE_CONFIG" -eq 1 ]; then
    NEW_CONFIG=1
fi

read_cfg() {
    python3 - "$CONFIG" "$1" <<'PY'
import json, sys
try:
    with open(sys.argv[1], encoding="utf-8") as fh:
        data = json.load(fh)
except FileNotFoundError:
    data = {}
print(data.get(sys.argv[2], ""))
PY
}

if [ "$NEW_CONFIG" -eq 0 ]; then
    [ -n "$LAB_HOST" ] || LAB_HOST="$(read_cfg lab_host)"
    [ -n "$WORKSPACE_LINUX" ] || WORKSPACE_LINUX="$(read_cfg workspace_root_linux)"
    [ -n "$WORKSPACE_WINDOWS" ] || WORKSPACE_WINDOWS="$(read_cfg workspace_root_windows)"
    [ -n "$PKG_DEST" ] || PKG_DEST="$(read_cfg package_path)"
    CONFIG_PORT="$(read_cfg port)"
    [ -n "$CONFIG_PORT" ] && PORT="$CONFIG_PORT"
fi

if [ "$NEW_CONFIG" -eq 1 ]; then
    [ -n "$LAB_HOST" ] || { echo "首次安装需要 --lab-host" >&2; exit 2; }
    [ -n "$PKG_SRC" ] || { echo "首次安装需要 --package" >&2; exit 2; }
    [ -n "$WORKSPACE_LINUX" ] || { echo "首次安装需要 --workspace-linux" >&2; exit 2; }
    [ -n "$WORKSPACE_WINDOWS" ] || { echo "首次安装需要 --workspace-windows" >&2; exit 2; }
fi
if [ -n "$PKG_SRC" ] && [ ! -f "$PKG_SRC" ]; then
    echo "安装包不存在：$PKG_SRC" >&2
    exit 2
fi
if [ -n "$PKG_SRC" ] && [ -z "$PKG_DEST" ]; then
    PKG_DEST="$PREFIX/enroll/$(basename "$PKG_SRC")"
fi
if [ -z "$PKG_DEST" ]; then
    PKG_DEST="$PREFIX/enroll/group.zip"
fi
PKG_DEST="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$PKG_DEST")"

if [ "$NEW_CONFIG" -eq 0 ] && [ -n "$PKG_SRC" ]; then
    # refresh installed package in place
    run install -d -m 0755 "$(dirname "$PKG_DEST")"
    run install -m 0600 "$PKG_SRC" "$PKG_DEST"
fi

if [ "$NEW_CONFIG" -eq 1 ]; then
    run install -d -m 0755 "$PREFIX" "$PREFIX/bin" "$PREFIX/lib" "$PREFIX/enroll" "$(dirname "$CONFIG")"
    run install -d -m 0755 "$(dirname "$PKG_DEST")"
    if [ -n "$PKG_SRC" ]; then
        run install -m 0600 "$PKG_SRC" "$PKG_DEST"
    fi
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] write $CONFIG (bind=$BIND port=$PORT lab_host=$LAB_HOST workspace=$WORKSPACE_LINUX)"
    else
        ENROLL_BIND="$BIND" ENROLL_PORT="$PORT" ENROLL_LAB_HOST="$LAB_HOST" \
        ENROLL_SSH_PORT="$SSH_PORT" ENROLL_WS_LINUX="$WORKSPACE_LINUX" \
        ENROLL_WS_WINDOWS="$WORKSPACE_WINDOWS" ENROLL_PKG="$PKG_DEST" \
        ENROLL_GROUP="$MEMBER_GROUP" ENROLL_HOST_KEY="$HOST_PUBKEY" \
        python3 - "$CONFIG" <<'PY'
import json, os, sys
cfg = {
    "bind": os.environ["ENROLL_BIND"],
    "port": int(os.environ["ENROLL_PORT"]),
    "tls_cert": os.environ.get("ENROLL_TLS_CERT", "/etc/lab/enroll/tls/cert.pem"),
    "tls_key": os.environ.get("ENROLL_TLS_KEY", "/etc/lab/enroll/tls/key.pem"),
    "state_dir": "/var/lib/lab/enroll",
    "package_path": os.environ["ENROLL_PKG"],
    "workspace_root_linux": os.environ["ENROLL_WS_LINUX"],
    "workspace_root_windows": os.environ["ENROLL_WS_WINDOWS"],
    "home_root": "/home",
    "member_group": os.environ["ENROLL_GROUP"],
    "invite_ttl_hours": 72,
    "max_body_bytes": 32768,
    "max_failed_per_minute": 10,
    "package_token_ttl_minutes": 15,
    "lab_host": os.environ["ENROLL_LAB_HOST"],
    "ssh_port": int(os.environ["ENROLL_SSH_PORT"]),
    "host_public_key_path": os.environ["ENROLL_HOST_KEY"],
    "labctl_relpath": "Public/Tools/labctl.sh",
}
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, ensure_ascii=False, indent=2)
    fh.write("\n")
PY
        chmod 0600 "$CONFIG"
    fi
fi

STATE_DIR="$(read_cfg state_dir)"
STATE_DIR="${STATE_DIR:-/var/lib/lab/enroll}"
CONFIG_TLS_CERT="$(read_cfg tls_cert)"
CONFIG_TLS_KEY="$(read_cfg tls_key)"
CONFIG_TLS_CERT="${CONFIG_TLS_CERT:-$TLS_CERT}"
CONFIG_TLS_KEY="${CONFIG_TLS_KEY:-$TLS_KEY}"
if [ -n "$PKG_SRC" ] && [ "$NEW_CONFIG" -eq 0 ]; then
    echo "[i] package refreshed at $PKG_DEST"
fi

# Install code + admin CLI.
run install -d -m 0755 "$PREFIX/lib" "$PREFIX/bin"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] cp -a $SRC -> $PREFIX/lib/enroll"
    echo "[dry-run] install $REPO_SRC/lab/bin/lab-enroll-admin -> $PREFIX/bin/lab-enroll-admin"
else
    rm -rf "$PREFIX/lib/enroll"
    cp -a "$SRC" "$PREFIX/lib/enroll"
    find "$PREFIX/lib/enroll" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
    find "$PREFIX/lib/enroll" -name '*.local.*' -delete 2>/dev/null || true
    chown -R root:root "$PREFIX/lib/enroll"
    chmod -R go-w "$PREFIX/lib/enroll"
    install -m 0755 "$REPO_SRC/lab/bin/lab-enroll-admin" "$PREFIX/bin/lab-enroll-admin"
fi

# TLS certificate (self-signed; fingerprint is pinned by the client).
if [ -f "$CONFIG_TLS_CERT" ] && [ -f "$CONFIG_TLS_KEY" ] && [ "$REGEN_TLS" -eq 0 ]; then
    echo "[i] keep existing TLS cert: $CONFIG_TLS_CERT"
else
    run install -d -m 0700 "$(dirname "$CONFIG_TLS_CERT")"
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] openssl req -x509 ... -out $CONFIG_TLS_CERT -keyout $CONFIG_TLS_KEY (SAN IP:$LAB_HOST)"
    else
        if [ -z "$LAB_HOST" ]; then echo "重新生成 TLS 需要 --lab-host（或保留配置里的 lab_host）" >&2; exit 2; fi
        openssl req -x509 -newkey rsa:2048 -nodes \
            -keyout "$CONFIG_TLS_KEY" -out "$CONFIG_TLS_CERT" \
            -days 3650 -subj "/CN=lab-enroll" -addext "subjectAltName=IP:$LAB_HOST" >/dev/null 2>&1
        chmod 0600 "$CONFIG_TLS_KEY"
        chmod 0644 "$CONFIG_TLS_CERT"
    fi
fi

# State directory + systemd unit.
run install -d -m 0700 "$STATE_DIR"
if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] install $SERVICE_SRC -> /etc/systemd/system/$SERVICE_NAME.service"
    echo "[dry-run] systemctl daemon-reload && systemctl enable --now $SERVICE_NAME"
else
    install -m 0644 "$SERVICE_SRC" "/etc/systemd/system/$SERVICE_NAME.service"
    systemctl daemon-reload
    systemctl enable "$SERVICE_NAME" >/dev/null 2>&1 || true
    systemctl restart "$SERVICE_NAME"
    sleep 1
    systemctl --no-pager --lines=5 status "$SERVICE_NAME" || true
fi

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] 完成；未改动系统"
    exit 0
fi

TLS_FP="$(python3 - "$CONFIG_TLS_CERT" <<'PY'
import hashlib, ssl, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    pem = fh.read()
print("SHA256:" + hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest())
PY
)"
echo
echo "[i] lab-enroll installed."
echo "[i] config: $CONFIG"
echo "[i] listen: https://$BIND:$PORT"
echo "[i] package: $PKG_DEST"
echo "[i] TLS 证书指纹: $TLS_FP"
echo "[i] 防火墙：请在 Windows 管理员 PowerShell 放行 TCP $PORT 入站（建议仅校园网/VPN 来源），"
echo "    可运行 lab/windows/install-enroll-firewall.ps1；放行后从另一台机器验证 https://$LAB_HOST:$PORT。"
echo "[i] 签发邀请：sudo $PREFIX/bin/lab-enroll-admin invite --name '<姓名>' --student-id '<学号>' --user '<用户名>'"
echo "[i] 查看状态：sudo $PREFIX/bin/lab-enroll-admin status"

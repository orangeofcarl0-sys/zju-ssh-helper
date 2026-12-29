#!/usr/bin/env bash
# install-mail.sh — install/refresh the lab-mail rule-based mailbox bridge.
#
# Run as root in WSL (after install-enroll.sh):
#   sudo bash lab/deploy/install-mail.sh --mailbox <AGENT_MAILBOX_ADDRESS>
#
# The service uses the Linux agently-cli binary with a root-only OAuth config
# directory (under state_dir/agent); it does not use the Windows user's DPAPI
# profile, so WSL members cannot invoke the mailbox through Windows interop.
set -euo pipefail

REPO_SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MAIL_SRC="$REPO_SRC/lab/mail"
PREFIX=/opt/lab
CONFIG=/etc/lab/mail.json
POLICY=/etc/lab/mail-policy.json
STATE_DIR=/var/lib/lab/mail
SERVICE_NAME=lab-mail
SERVICE_SRC="$REPO_SRC/lab/deploy/lab-mail.service"
CLI_VERSION=1.0.19
CLI_URL="https://registry.npmjs.org/@tencent-qqmail/agently-cli-linux-x64/-/agently-cli-linux-x64-${CLI_VERSION}.tgz"
CLI_SHA512="L1vJUJGPtu+/V+EVGa73kJFUt+CTuobGBrGKkoARJTheUwTUmjJcM5dV6"
CLI_SHA512="${CLI_SHA512}jhu+BI5BKQdRvCVvSI5U9uoyNDX1Q=="
INSTALLED_CLI="$PREFIX/mail/bin/agently-cli"
CLI_SRC=""
MAILBOX=""
MODE="observe"
FORCE_CONFIG=0
FORCE_CLI=0
DRY_RUN=0

usage() {
    cat <<'EOF'
用法: install-mail.sh [选项]
  --mailbox <addr>        本服务邮箱地址（写入配置；也可留空稍后手工填写）
  --mode <mode>           observe（默认，只观察/写待办）或 active（执行白名单动作）
  --config <path>        配置文件（默认 /etc/lab/mail.json）
  --policy <path>        策略文件（默认 /etc/lab/mail-policy.json）
  --state-dir <path>     状态/证书目录（默认 /var/lib/lab/mail）
  --prefix <path>        安装前缀（默认 /opt/lab）
  --cli-bin <file>       使用本机已有的 Linux agently-cli 二进制（离线安装）
  --force-cli            重新下载/安装固定版本 agently-cli
  --force-config         覆盖已存在的 mail.json / policy
  --dry-run              只打印动作，不改系统
  -h, --help
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --mailbox)         MAILBOX="${2:-}"; shift 2 ;;
        --mode)            MODE="${2:-}"; shift 2 ;;
        --config)          CONFIG="${2:-}"; shift 2 ;;
        --policy)          POLICY="${2:-}"; shift 2 ;;
        --state-dir)       STATE_DIR="${2:-}"; shift 2 ;;
        --prefix)          PREFIX="${2:-}"; shift 2 ;;
        --cli-bin)         CLI_SRC="${2:-}"; shift 2 ;;
        --force-cli)       FORCE_CLI=1; shift ;;
        --force-config)    FORCE_CONFIG=1; shift ;;
        --dry-run)         DRY_RUN=1; shift ;;
        -h|--help)         usage; exit 0 ;;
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
[ -d "$MAIL_SRC" ] || { echo "源码不完整：$MAIL_SRC" >&2; exit 1; }
[ -f "$SERVICE_SRC" ] || { echo "缺少 $SERVICE_SRC" >&2; exit 1; }
case "$MODE" in observe|active) ;; *) echo "--mode 只能是 observe 或 active" >&2; exit 2 ;; esac
python3 - <<'PY' || { echo "需要 Python 3.9+" >&2; exit 1; }
import sys
assert sys.version_info >= (3, 9)
PY

INSTALLED_CLI="$PREFIX/mail/bin/agently-cli"
STATE_DIR="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$STATE_DIR")"
CONFIG="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$CONFIG")"
POLICY="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$POLICY")"

cli_ok() {
    [ -x "$INSTALLED_CLI" ] && "$INSTALLED_CLI" --version 2>/dev/null | grep -q "$CLI_VERSION"
}

if [ "$DRY_RUN" -eq 0 ]; then
    run install -d -m 0755 "$PREFIX" "$PREFIX/bin" "$PREFIX/lib" "$PREFIX/mail" "$PREFIX/mail/bin"
    run install -d -m 0700 "$STATE_DIR" "$STATE_DIR/work" "$STATE_DIR/agent" "$STATE_DIR/pending"
else
    echo "[dry-run] install -d $PREFIX/mail/bin $STATE_DIR/{work,agent,pending}"
fi

# --- Python code + wrapper ---------------------------------------------------
if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] cp -a $MAIL_SRC -> $PREFIX/lib/mail"
    echo "[dry-run] install $REPO_SRC/lab/bin/lab-mail -> $PREFIX/bin/lab-mail"
else
    rm -rf "$PREFIX/lib/mail"
    cp -a "$MAIL_SRC" "$PREFIX/lib/mail"
    find "$PREFIX/lib/mail" -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
    find "$PREFIX/lib/mail" -name '*.local.*' -delete 2>/dev/null || true
    chown -R root:root "$PREFIX/lib/mail"
    chmod -R go-w "$PREFIX/lib/mail"
    install -m 0755 "$REPO_SRC/lab/bin/lab-mail" "$PREFIX/bin/lab-mail"
fi

# --- agently-cli Linux binary (pinned) --------------------------------------
if [ "$FORCE_CLI" -eq 0 ] && [ -z "$CLI_SRC" ] && cli_ok; then
    echo "[i] keep existing agently-cli: $INSTALLED_CLI"
elif [ "$DRY_RUN" -eq 1 ]; then
    if [ -n "$CLI_SRC" ]; then
        echo "[dry-run] install $CLI_SRC -> $INSTALLED_CLI"
    else
        echo "[dry-run] download agently-cli $CLI_VERSION and verify sha512, install -> $INSTALLED_CLI"
    fi
elif [ -n "$CLI_SRC" ]; then
    [ -f "$CLI_SRC" ] || { echo "CLI 二进制不存在：$CLI_SRC" >&2; exit 2; }
    install -m 0755 "$CLI_SRC" "$INSTALLED_CLI"
else
    TMPDIR="$(mktemp -d /tmp/lab-mail-cli.XXXXXX)"
    trap 'rm -rf "$TMPDIR"' EXIT
    curl -fsSL -m 120 -o "$TMPDIR/cli.tgz" "$CLI_URL"
    python3 - "$TMPDIR/cli.tgz" "$CLI_SHA512" "$TMPDIR/agently-cli" <<'PY'
import base64, hashlib, io, sys, tarfile
path, expected_b64, out = sys.argv[1], sys.argv[2], sys.argv[3]
data = open(path, "rb").read()
digest = base64.b64encode(hashlib.sha512(data).digest()).decode("ascii")
if digest != expected_b64:
    raise SystemExit("agently-cli 下载校验失败")
with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
    member = tar.getmember("package/bin/agently-cli")
    src = tar.extractfile(member)
    if src is None:
        raise SystemExit("tarball 缺少 agently-cli")
    with open(out, "wb") as fh:
        fh.write(src.read())
PY
    install -m 0755 "$TMPDIR/agently-cli" "$INSTALLED_CLI"
    rm -rf "$TMPDIR"
    trap - EXIT
    echo "[i] installed agently-cli $CLI_VERSION"
fi

# --- config + policy ---------------------------------------------------------
if [ ! -f "$CONFIG" ] || [ "$FORCE_CONFIG" -eq 1 ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] write $CONFIG (mode=$MODE mailbox=${MAILBOX:-<empty>})"
    else
        MAIL_CONFIG="$CONFIG" MAIL_POLICY="$POLICY" MAIL_STATE="$STATE_DIR" \
        MAIL_PREFIX="$PREFIX" MAIL_MODE="$MODE" MAIL_MAILBOX="$MAILBOX" \
        python3 - <<'PY'
import json, os
cfg = {
    "state_dir": os.environ["MAIL_STATE"],
    "policy_path": os.environ["MAIL_POLICY"],
    "mode": os.environ["MAIL_MODE"],
    "auto_invite": False,
    "faq": False,
    "poll_interval_seconds": 60,
    "inbox_limit": 20,
    "max_auto_replies_per_day": 20,
    "max_replies_per_sender_per_day": 2,
    "max_invites_per_sender_per_day": 1,
    "max_faq_per_sender_per_day": 1,
    "max_reply_attempts": 3,
    "max_body_chars": 20000,
    "cli_bin": os.path.join(os.environ["MAIL_PREFIX"], "mail", "bin", "agently-cli"),
    "cli_config_dir": os.path.join(os.environ["MAIL_STATE"], "agent"),
    "cli_home": os.environ["MAIL_STATE"],
    "cli_timeout_seconds": 60,
    "workdir": os.path.join(os.environ["MAIL_STATE"], "work"),
    "lab_enroll_admin": os.path.join(os.environ["MAIL_PREFIX"], "bin", "lab-enroll-admin"),
    "lab_enroll_config": "/etc/lab/enroll.json",
    "lab_enroll_script": os.path.join(os.environ["MAIL_PREFIX"], "lib", "enroll", "lab_enroll.py"),
    "invite_ttl_hours": 72,
}
mailbox = os.environ.get("MAIL_MAILBOX", "").strip()
if mailbox:
    cfg["mailbox"] = mailbox
with open(os.environ["MAIL_CONFIG"], "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, ensure_ascii=False, indent=2)
    fh.write("\n")
PY
        chmod 0600 "$CONFIG"
        chown root:root "$CONFIG"
    fi
fi

if [ ! -f "$POLICY" ] || [ "$FORCE_CONFIG" -eq 1 ]; then
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "[dry-run] write empty policy $POLICY (0600)"
    else
        printf '%s\n' '{' '  "roster": [],' '  "faq": []' '}' > "$POLICY"
        chmod 0600 "$POLICY"
        chown root:root "$POLICY"
    fi
fi

# --- systemd unit ------------------------------------------------------------
if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] install $SERVICE_SRC -> /etc/systemd/system/$SERVICE_NAME.service"
    echo "[dry-run] systemctl daemon-reload && systemctl enable --now $SERVICE_NAME"
    echo "[dry-run] 完成；未改动系统"
    exit 0
fi
install -m 0644 "$SERVICE_SRC" "/etc/systemd/system/$SERVICE_NAME.service"
systemctl daemon-reload
systemctl enable "$SERVICE_NAME" >/dev/null 2>&1 || true
systemctl restart "$SERVICE_NAME"
sleep 1
systemctl --no-pager --lines=5 status "$SERVICE_NAME" || true

echo
echo "[i] lab-mail installed."
echo "[i] config: $CONFIG (0600)"
echo "[i] policy: $POLICY (0600)"
echo "[i] state : $STATE_DIR (0700)"
echo "[i] mode  : $MODE；auto_invite/faq 默认关闭，确认后再编辑配置开启"
echo "[i] 首次授权（在站机 root 下运行，OAuth 链接用浏览器打开）："
echo "    sudo env HOME=$STATE_DIR AGENTLY_CLI_CONFIG_DIR=$STATE_DIR/agent AGENTLY_CLI_NO_UPDATE_NOTIFIER=1 \\"
echo "      $INSTALLED_CLI auth login"
echo "[i] 校验策略：$PREFIX/bin/lab-mail check-policy --config $CONFIG"
echo "[i] 单次轮询：$PREFIX/bin/lab-mail once --config $CONFIG"

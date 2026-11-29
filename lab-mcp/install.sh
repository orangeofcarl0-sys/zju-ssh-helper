#!/usr/bin/env bash
# lab-mcp/install.sh — install lab-mcp and generate an MCP client config.
#
# Public script: no workstation address, account or key is embedded.
# Connection values come from --config (default: ../group/config.local.json).
#
# Usage:
#   ./install.sh --user <linux-user>
#   ./install.sh --user <linux-user> --config <path> --key <path> --test
#   ./install.sh --user <linux-user> --dest <dir> --dry-run
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
USER_NAME=""
KEY="${HOME}/.ssh/lab_ed25519"
CONFIG="$(cd "$HERE/.." && pwd)/group/config.local.json"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/lab-mcp"
RUN_TEST=0
DRY_RUN=0

usage() {
    cat <<'EOF'
用法: install.sh --user <Linux用户名> [选项]
  --user <name>      你的 Linux 用户名（必填）
  --key <path>       私钥路径（默认 ~/.ssh/lab_ed25519）
  --config <path>    连接配置（默认 ../group/config.local.json）
  --dest <dir>       安装目录（默认 ${XDG_DATA_HOME:-~/.local/share}/lab-mcp）
  --test             安装后跑一次 labd hello
  --dry-run          只打印将写入的配置，不落盘
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --user)    USER_NAME="${2:-}"; shift 2 ;;
        --key)     KEY="${2:-}"; shift 2 ;;
        --config)  CONFIG="${2:-}"; shift 2 ;;
        --dest)    DEST="${2:-}"; shift 2 ;;
        --test)    RUN_TEST=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
    esac
done

[ -n "$USER_NAME" ] || { echo "--user 是必填项" >&2; exit 2; }
case "$USER_NAME" in
    *[[:space:]@]*) echo "--user 必须是 Linux 用户名（不能含空格或 @）" >&2; exit 2 ;;
esac

command -v python3 >/dev/null 2>&1 || { echo "找不到 python3" >&2; exit 1; }
[ -f "$CONFIG" ] || {
    echo "找不到配置: $CONFIG" >&2
    echo "向管理员索取 config.local.json，或用 --config <path> 指定。" >&2
    exit 1
}

# One Python call validates the config and prints three tab-separated fields.
IFS=$'\t' read -r LAB_HOST LAB_PORT REMOTE_CLIENT < <(python3 - "$CONFIG" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    d = json.load(f)
for k in ("lab_host", "lab_port", "remote_client"):
    if not d.get(k):
        raise SystemExit(f"config missing key: {k}")
print("\t".join(str(d[k]) for k in ("lab_host", "lab_port", "remote_client")))
PY
) || true
# Windows Python text mode may emit CRLF; strip a trailing \r per field.
LAB_HOST="${LAB_HOST%$'\r'}"
LAB_PORT="${LAB_PORT%$'\r'}"
REMOTE_CLIENT="${REMOTE_CLIENT%$'\r'}"
[ -n "${LAB_HOST:-}" ] || { echo "配置无效（缺少 lab_host/lab_port/remote_client）: $CONFIG" >&2; exit 1; }
case "$LAB_HOST" in
    \<*\>) echo "配置仍是占位符 lab_host: $LAB_HOST" >&2; exit 1 ;;
esac

if command -v sha256sum >/dev/null 2>&1; then
    (cd "$HERE" && sha256sum -c SHA256SUMS.txt >/dev/null) || {
        echo "lab_mcp.py 校验和不匹配；重新下载工具/zip" >&2; exit 1; }
elif command -v shasum >/dev/null 2>&1; then
    (cd "$HERE" && shasum -a 256 -c SHA256SUMS.txt >/dev/null) || {
        echo "lab_mcp.py 校验和不匹配；重新下载工具/zip" >&2; exit 1; }
else
    echo "找不到 sha256sum/shasum" >&2; exit 1
fi

TOOL="$HERE/lab_mcp.py"
TARGET="$DEST/lab_mcp.py"
CONFIG_OUT="$DEST/mcp-config.json"

json_config() {
    # Read the remote client inside Python: Git-for-Windows' MSYS would rewrite
    # a POSIX /opt/... value passed as an argv to a native binary.
    python3 - "$CONFIG" "$USER_NAME" "$KEY" "$TARGET" <<'PY'
import json, sys
config, user, key, tool = sys.argv[1:5]
with open(config, encoding="utf-8") as f:
    d = json.load(f)
print(json.dumps({"mcpServers": {"lab": {"command": "python3", "args": [tool], "env": {
    "LAB_HOST": d["lab_host"], "LAB_PORT": str(d["lab_port"]), "LAB_USER": user,
    "LAB_KEY": key, "LAB_REMOTE_CLIENT": d["remote_client"]}}}}, indent=2, ensure_ascii=False))
PY
}

if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry] config : $CONFIG"
    echo "[dry] tool   : $TOOL"
    echo "[dry] dest   : $TARGET"
    echo "[dry] mcp    : $CONFIG_OUT"
    echo "[dry] python : python3"
    echo
    json_config
    exit 0
fi

stamp="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$DEST"
for f in "$TARGET" "$CONFIG_OUT"; do
    [ -e "$f" ] && cp -p "$f" "$f.bak-$stamp"
done
cp -p "$TOOL" "$TARGET"
json_config > "$CONFIG_OUT"

echo "[i] installed $TARGET"
echo "[i] generated $CONFIG_OUT"
echo
echo "把 mcpServers 块合并进 MCP 客户端配置，然后重启客户端："
echo
cat "$CONFIG_OUT"
echo

if [ ! -f "$KEY" ]; then
    echo "[!] 私钥不存在: $KEY（配置已生成；用 --key 指定正确路径）" >&2
fi

if [ "$RUN_TEST" -eq 1 ]; then
    # Keep the remote /opt/... path verbatim on Git Bash; ignored elsewhere.
    MSYS2_ARG_CONV_EXCL='*' ssh -T -p "$LAB_PORT" -i "$KEY" \
        -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=10 \
        "$USER_NAME@$LAB_HOST" "$REMOTE_CLIENT --call hello '{}'"
fi

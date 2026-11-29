#!/usr/bin/env bash
# Replace /etc/sudoers.d/90-lab-members with the "no general sudo" version.
#
# This deliberately removes `%labusers ALL=(ALL:ALL) NOPASSWD: ALL`.
# Members do not need sudo: labd-client uses the group-accessible Unix
# socket, and labd performs privileged operations as root.
#
# Run as root, and only after you have another root path (console, or
# `wsl -u root` from Windows) in case something goes wrong.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROPOSED="$SRC/deploy/sudoers.d/90-lab-members.proposed"
TARGET=/etc/sudoers.d/90-lab-members

[ "$(id -u)" -eq 0 ] || { echo "需要 root" >&2; exit 1; }
[ -f "$PROPOSED" ] || { echo "缺少 $PROPOSED" >&2; exit 1; }

TMP="$(mktemp /etc/sudoers.d/90-lab-members.XXXXXX)"
trap 'rm -f "$TMP"' EXIT
install -m 0440 -o root -g root "$PROPOSED" "$TMP"
visudo -cf "$TMP"
if [ -f "$TARGET" ]; then
    cp -a "$TARGET" "$TARGET.bak.$(date +%Y%m%d-%H%M%S)"
fi
mv "$TMP" "$TARGET"
trap - EXIT
echo "[OK] installed $TARGET"
echo "验证："
echo "  sudo -n -l -U <LAB_USER>   # 应不再显示 NOPASSWD: ALL"
echo "回滚："
echo "  cp -a $TARGET.bak.<timestamp> $TARGET"

"""Admin helpers for lab-enroll (invite creation, listing, revocation)."""
from __future__ import annotations

import hashlib
import re
import ssl
from typing import Any, Dict, Optional

from .config import Config
from .provision import USER_RE
from .store import Store, StoreError

NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
STUDENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
PUBLIC_SCRIPT_URL = (
    "https://raw.githubusercontent.com/orangeofcarl0-sys/zju-ssh-helper/main/lab/enroll/lab_enroll.py"
)


def cert_fingerprint(cert_path: str) -> Optional[str]:
    try:
        with open(cert_path, encoding="utf-8") as handle:
            pem = handle.read()
        der = ssl.PEM_cert_to_DER_cert(pem)
    except (OSError, ValueError):
        return None
    return "SHA256:" + hashlib.sha256(der).hexdigest()


def validate_invite_fields(cfg: Config, *, name: str, student_id: str, user: str) -> Dict[str, str]:
    name = str(name or "").strip()
    student_id = str(student_id or "").strip()
    user = str(user or "").strip()
    if not NAME_RE.match(name):
        raise StoreError("姓名不能为空且不能含控制字符（最多 64 字符）")
    if not STUDENT_ID_RE.match(student_id):
        raise StoreError("学号/工号只能包含字母、数字、下划线和连字符（最多 32 字符）")
    if not USER_RE.match(user):
        raise StoreError("用户名必须是小写字母开头、只含小写字母/数字/下划线/连字符的 2–32 位字符串")
    if user.casefold() in {item.casefold() for item in cfg.reserved_users}:
        raise StoreError(f"用户名 {user} 是保留/服务名，不能用于成员开户")
    return {"name": name, "student_id": student_id, "user": user}


def create_invite(
    cfg: Config,
    store: Store,
    *,
    name: str,
    student_id: str,
    user: str,
    note: str = "",
    ttl_hours: Optional[int] = None,
) -> Dict[str, Any]:
    fields = validate_invite_fields(cfg, name=name, student_id=student_id, user=user)
    ttl = int(ttl_hours if ttl_hours is not None else cfg.invite_ttl_hours)
    if ttl < 1 or ttl > 24 * 365:
        raise StoreError("有效期必须在 1–8760 小时之间")
    note = str(note or "").strip()[:200]
    return store.create_invite(
        user=fields["user"], name=fields["name"], student_id=fields["student_id"], note=note, ttl_hours=ttl
    )


def invite_message(cfg: Config, invite: Dict[str, Any], tls_fingerprint: Optional[str]) -> str:
    fp = tls_fingerprint or "<运行 install-enroll.sh 后得到 TLS 证书指纹>"
    status = invite.get("status")
    lines = [
        "lab-enroll 一次性邀请（请私发成员，不要转发到群里）",
        "",
        f"  成员：{invite['name']}（{invite['student_id']}）",
        f"  用户名：{invite['user']}",
        f"  邀请码：{invite['code']}",
        f"  有效期至：{invite['expires_at']}",
        f"  登记地址：{cfg.server_url}",
        f"  TLS 证书指纹：{fp}",
        "",
        "成员在本机（Windows 10/11 或 macOS/Linux，需 Python 3.9+ 与 OpenSSH）运行：",
        "",
        f"  python lab_enroll.py --server {cfg.server_url} --tls-fingerprint {fp} \\",
        f"      --code {invite['code']} --name \"{invite['name']}\" --student-id {invite['student_id']}",
        "",
        f"脚本获取：{PUBLIC_SCRIPT_URL}",
        "（或从最新公开 Release 的完整包 lab/enroll/lab_enroll.py 取出）",
        "脚本会检查/生成本机 ~/.ssh/lab_ed25519，提交公钥并自动下载、校验、解压组内包。",
    ]
    if status:
        lines.append("")
        lines.append(f"当前状态：{status}")
    return "\n".join(lines)


def format_invites(invites) -> str:
    if not invites:
        return "（暂无邀请）"
    lines = ["ID\t状态\t用户名\t姓名\t学号/工号\t创建\t过期\t使用/撤销"]
    for item in invites:
        lines.append(
            "\t".join(
                [
                    str(item["id"]),
                    item["status"],
                    item["user"],
                    item["name"],
                    item["student_id"],
                    item["created_at"],
                    item["expires_at"],
                    item.get("used_at") or item.get("revoked_at") or "-",
                ]
            )
        )
    return "\n".join(lines)


def format_enrollments(enrollments) -> str:
    if not enrollments:
        return "（暂无登记记录）"
    lines = ["ID\t时间\t用户名\t姓名\t学号/工号\t设备\t公钥指纹"]
    for item in enrollments:
        lines.append(
            "\t".join(
                [
                    str(item["id"]),
                    item["created_at"],
                    item["user"],
                    item["name"],
                    item["student_id"],
                    item["device"],
                    item["fingerprint"],
                ]
            )
        )
    return "\n".join(lines)

"""Peer identity and user sync.

Identity comes from the kernel: SO_PEERCRED on the Unix socket.  We never
trust a uid supplied in the JSON-RPC body.
"""
from __future__ import annotations

import grp
import pwd
import socket
import struct
import threading
from typing import Optional

from .db import Database, utcnow

_ROLE_ADMIN = "admin"
_ROLE_EXECUTOR = "executor"
_ROLE_USER = "user"


def peer_uid(sock: socket.socket) -> int:
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _pid, uid, _gid = struct.unpack("3i", raw)
    return uid


def peer_pid(sock: socket.socket) -> int:
    raw = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    pid, _uid, _gid = struct.unpack("3i", raw)
    return pid


def labusers_members() -> set[str]:
    """Accounts recognized as lab members.

    `labusers` is the historical group; `labmembers` exists for accounts that
    must not inherit labusers' sudoers rule.  Both are additive.
    """
    names: set[str] = set()
    for group in ("labusers", "labmembers"):
        try:
            names.update(grp.getgrnam(group).gr_mem)
        except KeyError:
            pass
    return names


_sync_lock = threading.Lock()


def sync_users(db: Database, admin_uid: int = 1000, executor_name: str = "labexec") -> None:
    """Upsert local accounts into the users table.

    Roles:
      - admin_uid -> admin
      - executor_name -> executor
      - members of labusers/labmembers -> user
    """
    with _sync_lock:
        members = labusers_members()
        now = utcnow()
        for pw in pwd.getpwall():
            # The executor is a system account (uid < 1000) but must be
            # registered explicitly; check it before the uid filter.
            if pw.pw_name == executor_name:
                role = _ROLE_EXECUTOR
            elif pw.pw_uid < 1000 or pw.pw_uid >= 65000:
                continue
            elif pw.pw_uid == admin_uid:
                role = _ROLE_ADMIN
            elif pw.pw_name in members:
                role = _ROLE_USER
            else:
                # Local service/test accounts are not lab users; skip.
                continue
            db.execute(
                """INSERT INTO users(uid, name, role, created)
                   VALUES(?,?,?,?)
                   ON CONFLICT(uid) DO UPDATE SET name=excluded.name, role=excluded.role""",
                (pw.pw_uid, pw.pw_name, role, now),
            )


def get_user(db: Database, uid: int) -> Optional[dict]:
    row = db.one("SELECT * FROM users WHERE uid=?", (uid,))
    return dict(row) if row else None


def role_of(db: Database, uid: int) -> Optional[str]:
    row = db.one("SELECT role FROM users WHERE uid=?", (uid,))
    return row["role"] if row else None


def require_role(db: Database, uid: int, *roles: str) -> dict:
    user = get_user(db, uid)
    if not user:
        raise PermissionError(f"unknown uid {uid}")
    if user["role"] not in roles:
        raise PermissionError(f"uid {uid} ({user['name']}) role={user['role']} not in {roles}")
    return user

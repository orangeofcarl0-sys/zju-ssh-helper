"""SQLite state and audit log for lab-enroll."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> datetime:
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def normalize_code(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper())


def hash_code(code: str) -> str:
    return hashlib.sha256(normalize_code(code).encode("ascii")).hexdigest()


def generate_code() -> str:
    raw = base64.b32encode(secrets.token_bytes(10)).decode("ascii").rstrip("=")
    return "-".join(raw[i : i + 4] for i in range(0, len(raw), 4))


def hash_token(token: str) -> str:
    return hashlib.sha256(str(token).encode("ascii")).hexdigest()


class StoreError(RuntimeError):
    pass


_SCHEMA = """
CREATE TABLE IF NOT EXISTS invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code_hash TEXT NOT NULL UNIQUE,
    user TEXT NOT NULL,
    name TEXT NOT NULL,
    student_id TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS enrollments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invite_id INTEGER NOT NULL,
    user TEXT NOT NULL,
    name TEXT NOT NULL,
    student_id TEXT NOT NULL,
    device TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    pubkey TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS package_tokens (
    token_hash TEXT PRIMARY KEY,
    enrollment_id INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
"""


class Audit:
    """Append-only JSONL audit trail (never store invite codes or private keys)."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def write(self, event: str, **fields: Any) -> None:
        record = {"ts": iso(utcnow()), "event": event}
        record.update(fields)
        line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        with self._lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line)


class Store:
    def __init__(self, path: str, *, clock=utcnow):
        self.path = path
        self._clock = clock
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- invites -------------------------------------------------------------

    def create_invite(
        self,
        *,
        user: str,
        name: str,
        student_id: str,
        note: str = "",
        ttl_hours: int = 72,
    ) -> Dict[str, Any]:
        now = self._clock()
        expires = now + timedelta(hours=int(ttl_hours))
        with self._lock:
            for _ in range(8):
                code = generate_code()
                digest = hash_code(code)
                try:
                    cur = self._conn.execute(
                        "INSERT INTO invites (code_hash, user, name, student_id, note, created_at, expires_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (digest, user, name, student_id, note, iso(now), iso(expires)),
                    )
                    self._conn.commit()
                    return {
                        "id": cur.lastrowid,
                        "code": code,
                        "user": user,
                        "name": name,
                        "student_id": student_id,
                        "note": note,
                        "created_at": iso(now),
                        "expires_at": iso(expires),
                        "used_at": None,
                        "revoked_at": None,
                    }
                except sqlite3.IntegrityError:
                    continue
        raise StoreError("无法生成唯一邀请码")

    def get_invite_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        normalized = normalize_code(code)
        if len(normalized) < 8:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM invites WHERE code_hash = ?", (hash_code(normalized),)
            ).fetchone()
        return dict(row) if row else None

    def get_invite(self, invite_id: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM invites WHERE id = ?", (int(invite_id),)).fetchone()
        return dict(row) if row else None

    def invite_status(self, invite: Dict[str, Any]) -> str:
        if invite.get("revoked_at"):
            return "revoked"
        if invite.get("used_at"):
            return "used"
        if parse_iso(invite["expires_at"]) <= self._clock():
            return "expired"
        return "active"

    def consume_invite(self, invite_id: int) -> bool:
        now = self._clock()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE invites SET used_at = ? WHERE id = ? AND used_at IS NULL AND revoked_at IS NULL",
                (iso(now), int(invite_id)),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def revoke_invite(self, *, invite_id: Optional[int] = None, code: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if invite_id is not None:
                invite = self.get_invite(invite_id)
            elif code:
                invite = self.get_invite_by_code(code)
            else:
                raise StoreError("需要邀请编号或邀请码")
            if not invite:
                raise StoreError("邀请不存在")
            status = self.invite_status(invite)
            if status == "used":
                raise StoreError("邀请已使用，无法撤销")
            if status == "revoked":
                return invite
            now = iso(self._clock())
            self._conn.execute("UPDATE invites SET revoked_at = ? WHERE id = ?", (now, invite["id"]))
            self._conn.commit()
            invite["revoked_at"] = now
            invite["status"] = "revoked"
            return invite

    def list_invites(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM invites ORDER BY id DESC").fetchall()
        result: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["status"] = self.invite_status(item)
            item.pop("code_hash", None)
            result.append(item)
        return result

    # -- enrollments ---------------------------------------------------------

    def add_enrollment(
        self,
        *,
        invite_id: int,
        user: str,
        name: str,
        student_id: str,
        device: str,
        fingerprint: str,
        pubkey: str,
    ) -> Dict[str, Any]:
        now = iso(self._clock())
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO enrollments (invite_id, user, name, student_id, device, fingerprint, pubkey, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (int(invite_id), user, name, student_id, device, fingerprint, pubkey, now),
            )
            self._conn.commit()
            return {
                "id": cur.lastrowid,
                "invite_id": int(invite_id),
                "user": user,
                "name": name,
                "student_id": student_id,
                "device": device,
                "fingerprint": fingerprint,
                "created_at": now,
            }

    def list_enrollments(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, invite_id, user, name, student_id, device, fingerprint, created_at"
                " FROM enrollments ORDER BY id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def find_duplicate_fingerprint(self, fingerprint: str, *, exclude_user: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM enrollments WHERE fingerprint = ? ORDER BY id DESC LIMIT 1", (fingerprint,)
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        if exclude_user and item["user"] == exclude_user:
            return None
        return item

    # -- one-time package download tokens -----------------------------------

    def create_package_token(self, enrollment_id: int, ttl_minutes: int) -> Tuple[str, str]:
        token = secrets.token_urlsafe(32)
        expires = iso(self._clock() + timedelta(minutes=int(ttl_minutes)))
        with self._lock:
            self._conn.execute(
                "INSERT INTO package_tokens (token_hash, enrollment_id, expires_at) VALUES (?, ?, ?)",
                (hash_token(token), int(enrollment_id), expires),
            )
            self._conn.commit()
        return token, expires

    def consume_package_token(self, token: str) -> Optional[Dict[str, Any]]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", token or ""):
            return None
        digest = hash_token(token)
        now = self._clock()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM package_tokens WHERE token_hash = ?", (digest,)
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            if item.get("used_at") or parse_iso(item["expires_at"]) <= now:
                return None
            cur = self._conn.execute(
                "UPDATE package_tokens SET used_at = ? WHERE token_hash = ? AND used_at IS NULL",
                (iso(now), digest),
            )
            self._conn.commit()
            if cur.rowcount != 1:
                return None
        return item

    def counts(self) -> Dict[str, int]:
        with self._lock:
            invites = self._conn.execute("SELECT COUNT(*) FROM invites").fetchone()[0]
            enrollments = self._conn.execute("SELECT COUNT(*) FROM enrollments").fetchone()[0]
        return {"invites": int(invites), "enrollments": int(enrollments)}

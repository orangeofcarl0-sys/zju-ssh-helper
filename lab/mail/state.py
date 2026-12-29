"""SQLite state, audit log, and pending-mail archive for lab-mail."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from .config import MailConfig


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


def chmod_private(path: str, mode: int) -> None:
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def prepare_dirs(cfg: MailConfig) -> None:
    for path, mode in (
        (cfg.state_dir, 0o700),
        (cfg.pending_dir, 0o700),
        (cfg.workdir, 0o700),
        (cfg.cli_config_dir, 0o700),
    ):
        os.makedirs(path, exist_ok=True)
        chmod_private(path, mode)


class Audit:
    """Append-only JSONL audit trail. Never write mail bodies or invite codes."""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    def write(self, event: str, **fields: Any) -> None:
        record: Dict[str, Any] = {"ts": iso(utcnow()), "event": event}
        record.update(fields)
        line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
        with self._lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line)
            chmod_private(self.path, 0o600)


_COLUMNS = {
    "rfc_message_id",
    "sender",
    "sender_name",
    "subject",
    "received_at",
    "first_seen",
    "updated_at",
    "status",
    "action",
    "reason",
    "invite_id",
    "invite_code",
    "invite_user",
    "reply_body",
    "rule_id",
    "reply_attempts",
    "reply_sent_at",
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    message_id TEXT PRIMARY KEY,
    rfc_message_id TEXT NOT NULL DEFAULT '',
    sender TEXT NOT NULL DEFAULT '',
    sender_name TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    received_at TEXT NOT NULL DEFAULT '',
    first_seen TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    action TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    invite_id INTEGER,
    invite_code TEXT NOT NULL DEFAULT '',
    invite_user TEXT NOT NULL DEFAULT '',
    reply_body TEXT NOT NULL DEFAULT '',
    rule_id TEXT NOT NULL DEFAULT '',
    reply_attempts INTEGER NOT NULL DEFAULT 0,
    reply_sent_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_rfc ON messages(rfc_message_id);
CREATE INDEX IF NOT EXISTS idx_messages_sender ON messages(sender, first_seen);
CREATE INDEX IF NOT EXISTS idx_messages_status ON messages(status);
"""


class StateStore:
    def __init__(self, path: str, *, clock=utcnow):
        self.path = path
        self._clock = clock
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
        chmod_private(path, 0o600)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _now(self) -> str:
        return iso(self._clock())

    def insert_message(
        self,
        *,
        message_id: str,
        rfc_message_id: str = "",
        sender: str = "",
        sender_name: str = "",
        subject: str = "",
        received_at: str = "",
        status: str = "new",
        action: str = "",
        reason: str = "",
    ) -> bool:
        now = self._now()
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO messages"
                " (message_id, rfc_message_id, sender, sender_name, subject, received_at,"
                "  first_seen, updated_at, status, action, reason)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    message_id,
                    rfc_message_id,
                    sender,
                    sender_name,
                    subject,
                    received_at,
                    now,
                    now,
                    status,
                    action,
                    reason,
                ),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def get_message(self, message_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM messages WHERE message_id = ?", (message_id,)
            ).fetchone()
        return dict(row) if row else None

    def find_by_rfc(self, rfc_message_id: str) -> Optional[Dict[str, Any]]:
        if not rfc_message_id:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM messages WHERE rfc_message_id = ? AND rfc_message_id != ''"
                " ORDER BY first_seen ASC LIMIT 1",
                (rfc_message_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_message(self, message_id: str, **fields: Any) -> None:
        unknown = set(fields) - _COLUMNS - {"updated_at"}
        if unknown:
            raise ValueError(f"unknown message columns: {sorted(unknown)}")
        if not fields:
            return
        fields["updated_at"] = self._now()
        columns = ", ".join(f"{name} = ?" for name in fields)
        values = list(fields.values()) + [message_id]
        with self._lock:
            self._conn.execute(f"UPDATE messages SET {columns} WHERE message_id = ?", values)
            self._conn.commit()

    def list_by_status(self, status: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM messages WHERE status = ? ORDER BY first_seen ASC LIMIT ?",
                (status, int(limit)),
            ).fetchall()
        return [dict(row) for row in rows]

    def count_replies_since(self, since: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM messages WHERE reply_sent_at IS NOT NULL AND reply_sent_at >= ?",
                (since,),
            ).fetchone()
        return int(row[0] or 0)

    def count_sender_replies_since(
        self, sender: str, since: str, *, action: Optional[str] = None
    ) -> int:
        sql = (
            "SELECT COUNT(*) FROM messages WHERE sender = ? AND reply_sent_at IS NOT NULL"
            " AND reply_sent_at >= ?"
        )
        params: List[Any] = [sender, since]
        if action is not None:
            sql += " AND action = ?"
            params.append(action)
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
        return int(row[0] or 0)

    def count_sender_invites_since(self, sender: str, since: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM messages WHERE sender = ? AND invite_id IS NOT NULL"
                " AND first_seen >= ?",
                (sender, since),
            ).fetchone()
        return int(row[0] or 0)

    def counts(self) -> Dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS n FROM messages GROUP BY status"
            ).fetchall()
            result = {str(row["status"]): int(row["n"]) for row in rows}
        result["total"] = sum(result.values())
        return result


def pending_path(cfg: MailConfig, message_id: str) -> str:
    digest = hashlib.sha256(str(message_id).encode("utf-8")).hexdigest()[:24]
    return os.path.join(cfg.pending_dir, f"{digest}.json")


def write_pending(cfg: MailConfig, payload: Dict[str, Any]) -> str:
    os.makedirs(cfg.pending_dir, exist_ok=True)
    chmod_private(cfg.pending_dir, 0o700)
    message_id = str(payload.get("message_id") or "")
    target = pending_path(cfg, message_id)
    fd, tmp = tempfile.mkstemp(prefix=".pending-", dir=cfg.pending_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
        chmod_private(tmp, 0o600)
        os.replace(tmp, target)
        chmod_private(target, 0o600)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def remove_pending(cfg: MailConfig, message_id: str) -> None:
    try:
        os.unlink(pending_path(cfg, message_id))
    except OSError:
        pass

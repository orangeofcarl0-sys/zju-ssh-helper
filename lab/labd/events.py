"""Event bus with long-poll support.

Events are persisted in SQLite (seq is monotonic).  A condition variable
wakes pollers when a new event is appended.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, List, Optional

from .db import Database, utcnow


class EventBus:
    def __init__(self, db: Database):
        self.db = db
        self.cond = threading.Condition()

    def emit(
        self,
        uid: Optional[int],
        type_: str,
        payload: Any = None,
        job_id: Optional[str] = None,
    ) -> int:
        with self.db.lock:
            cur = self.db.conn.execute(
                "INSERT INTO events(ts, uid, type, job_id, payload_json) VALUES(?,?,?,?,?)",
                (utcnow(), uid, type_, job_id, json.dumps(payload or {}, ensure_ascii=False)),
            )
            self.db.conn.commit()
            seq = int(cur.lastrowid)
        with self.cond:
            self.cond.notify_all()
        return seq

    def poll(
        self,
        uid: int,
        since: int = 0,
        timeout: float = 30.0,
        limit: int = 200,
    ) -> List[dict]:
        deadline = time.time() + max(0.0, timeout)
        while True:
            rows = self.db.query(
                """SELECT seq, ts, uid, type, job_id, payload_json
                   FROM events
                   WHERE seq > ? AND (uid IS NULL OR uid = ?)
                   ORDER BY seq ASC LIMIT ?""",
                (since, uid, limit),
            )
            if rows or time.time() >= deadline:
                return [
                    {
                        "seq": r["seq"],
                        "ts": r["ts"],
                        "uid": r["uid"],
                        "type": r["type"],
                        "job_id": r["job_id"],
                        "payload": json.loads(r["payload_json"] or "{}"),
                    }
                    for r in rows
                ]
            with self.cond:
                remaining = max(0.0, deadline - time.time())
                self.cond.wait(min(1.0, remaining))

    def wake(self) -> None:
        with self.cond:
            self.cond.notify_all()

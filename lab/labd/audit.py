"""Append-only, hash-chained audit log."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Optional

from .db import Database, canonical_json, utcnow


def append(
    db: Database,
    uid: Optional[int],
    action: str,
    target: str = "",
    decision: str = "",
    result: str = "",
    detail: Any = None,
) -> str:
    with db.lock:
        prev = db.conn.execute(
            "SELECT row_hash FROM audit ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prev_hash = prev["row_hash"] if prev else ""
        ts = utcnow()
        row = {
            "ts": ts,
            "uid": uid,
            "action": action,
            "target": target,
            "decision": decision,
            "result": result,
            "detail": detail or {},
            "prev_hash": prev_hash,
        }
        row_hash = hashlib.sha256(
            (prev_hash + canonical_json(row)).encode("utf-8")
        ).hexdigest()
        db.conn.execute(
            """INSERT INTO audit(ts, uid, action, target, decision, result,
                                 detail_json, prev_hash, row_hash)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                ts,
                uid,
                action,
                target,
                decision,
                result,
                json.dumps(detail or {}, ensure_ascii=False),
                prev_hash,
                row_hash,
            ),
        )
        db.conn.commit()
        return row_hash


def verify(db: Database) -> dict:
    """Recompute the chain. Returns {ok, checked, first_bad}."""
    rows = db.query("SELECT * FROM audit ORDER BY seq")
    prev_hash = ""
    checked = 0
    for row in rows:
        detail = json.loads(row["detail_json"] or "{}")
        payload = {
            "ts": row["ts"],
            "uid": row["uid"],
            "action": row["action"],
            "target": row["target"],
            "decision": row["decision"],
            "result": row["result"],
            "detail": detail,
            "prev_hash": prev_hash,
        }
        expected = hashlib.sha256(
            (prev_hash + canonical_json(payload)).encode("utf-8")
        ).hexdigest()
        if row["prev_hash"] != prev_hash or row["row_hash"] != expected:
            return {"ok": False, "checked": checked, "first_bad": row["seq"]}
        prev_hash = row["row_hash"]
        checked += 1
    return {"ok": True, "checked": checked, "first_bad": None}


def anchor(db: Database, path: str) -> str:
    """Write the current chain head to a small anchor file."""
    row = db.one("SELECT seq, row_hash FROM audit ORDER BY seq DESC LIMIT 1")
    head = row["row_hash"] if row else ""
    seq = row["seq"] if row else 0
    line = f"{utcnow()}\tseq={seq}\thead={head}\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)
    return line.strip()

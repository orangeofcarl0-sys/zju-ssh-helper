"""Soft usage accounting (no hard quota on /mnt/d)."""
from __future__ import annotations

import os
import subprocess
from typing import Dict, List, Optional

from .config import Config
from .db import Database, utcnow


def du_bytes(path: str, timeout: int = 60) -> int:
    try:
        out = subprocess.run(
            ["du", "-sb", path],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if out.returncode != 0 or not out.stdout.strip():
            return 0
        return int(out.stdout.split()[0])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def scan_all(db: Database, config: Config, timeout: int = 60) -> List[dict]:
    """Scan top-level member directories under the shared root."""
    rows: List[dict] = []
    ts = utcnow()
    try:
        entries = sorted(os.scandir(config.lab_root), key=lambda e: e.name.lower())
    except OSError:
        return rows
    for entry in entries:
        if not entry.is_dir(follow_symlinks=False):
            continue
        # Public is shared infrastructure; still report it.
        size = du_bytes(entry.path, timeout=timeout)
        owner = db.one("SELECT uid FROM users WHERE name=?", (entry.name,))
        uid = int(owner["uid"]) if owner else 0
        db.execute(
            """INSERT OR REPLACE INTO usage(uid, project_id, ts, bytes, files, docker_bytes)
               VALUES(?,?,?,?,?,?)""",
            (uid, entry.name, ts, size, 0, 0),
        )
        rows.append({"name": entry.name, "uid": uid, "bytes": size, "ts": ts})
    return rows


def latest(db: Database) -> List[dict]:
    rows = db.query(
        """SELECT uid, project_id, ts, bytes, files, docker_bytes
           FROM usage
           WHERE (uid, project_id, ts) IN (
             SELECT uid, project_id, MAX(ts) FROM usage GROUP BY uid, project_id
           )
           ORDER BY bytes DESC"""
    )
    return [dict(r) for r in rows]


def total_bytes(db: Database) -> int:
    return sum(int(r["bytes"]) for r in latest(db))

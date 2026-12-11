"""SQLite schema and small helpers for labd.

One connection guarded by an RLock is enough for a single workstation with
3-10 users.  WAL keeps readers from blocking the scheduler's writes.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Iterable, Optional


SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    uid          INTEGER PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    role         TEXT NOT NULL DEFAULT 'user',   -- user | admin | executor
    weight       REAL NOT NULL DEFAULT 1.0,
    quota_soft_gb REAL NOT NULL DEFAULT 50.0,
    quota_hard_gb REAL NOT NULL DEFAULT 100.0,
    created      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id         TEXT PRIMARY KEY,
    owner_uid  INTEGER NOT NULL,
    root       TEXT NOT NULL,
    mode       TEXT NOT NULL DEFAULT 'local',    -- local | hybrid | remote
    quota_gb   REAL,
    ttl_days   INTEGER,
    created    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id             TEXT PRIMARY KEY,
    project_id     TEXT,
    uid            INTEGER NOT NULL,
    class          TEXT NOT NULL,
    kind           TEXT NOT NULL,
    argv_json      TEXT NOT NULL,
    cwd            TEXT NOT NULL,
    env_json       TEXT,
    resources_json TEXT NOT NULL,
    state          TEXT NOT NULL,
    priority       INTEGER NOT NULL DEFAULT 0,
    idempotency_key TEXT,
    submitted_at   TEXT NOT NULL,
    admitted_at    TEXT,
    started_at     TEXT,
    ended_at       TEXT,
    exit_code      INTEGER,
    worker_id      TEXT,
    pid            INTEGER,
    est_sec        INTEGER,
    timeout_sec    INTEGER,
    peak_rss_mb    INTEGER,
    gpu_sec        INTEGER,
    error          TEXT,
    log_path       TEXT,
    retries        INTEGER NOT NULL DEFAULT 0,
    origin         TEXT,
    request_id     TEXT,
    requested_by   TEXT,
    snapshot_json  TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_state ON jobs(state);
CREATE INDEX IF NOT EXISTS idx_jobs_uid   ON jobs(uid);
CREATE INDEX IF NOT EXISTS idx_jobs_submitted ON jobs(submitted_at);
CREATE INDEX IF NOT EXISTS idx_jobs_ended ON jobs(ended_at);

CREATE TABLE IF NOT EXISTS events (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    uid          INTEGER,              -- NULL = broadcast
    type         TEXT NOT NULL,
    job_id       TEXT,
    payload_json TEXT
);

CREATE TABLE IF NOT EXISTS approvals (
    id           TEXT PRIMARY KEY,
    job_id       TEXT,
    uid          INTEGER NOT NULL,
    action       TEXT NOT NULL,
    risk         TEXT NOT NULL,
    state        TEXT NOT NULL,        -- pending | accepted | declined | expired
    requested_at TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    decided_by   INTEGER,
    decided_at   TEXT
);

CREATE TABLE IF NOT EXISTS usage (
    uid         INTEGER NOT NULL,
    project_id  TEXT,
    ts          TEXT NOT NULL,
    bytes       INTEGER NOT NULL DEFAULT 0,
    files       INTEGER NOT NULL DEFAULT 0,
    docker_bytes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (uid, project_id, ts)
);

CREATE TABLE IF NOT EXISTS workers (
    id             TEXT PRIMARY KEY,
    host           TEXT,
    last_heartbeat TEXT,
    capacity_json  TEXT,
    version        TEXT,
    state          TEXT
);

CREATE TABLE IF NOT EXISTS incidents (
    id           TEXT PRIMARY KEY,
    ts           TEXT NOT NULL,
    severity     TEXT NOT NULL,
    source       TEXT,
    details_json TEXT,
    actions_json TEXT,
    resolved_at  TEXT
);

CREATE TABLE IF NOT EXISTS audit (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    uid         INTEGER,
    action      TEXT NOT NULL,
    target      TEXT,
    decision    TEXT,
    result      TEXT,
    detail_json TEXT,
    prev_hash   TEXT,
    row_hash    TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class Database:
    def __init__(self, path: str):
        self.path = path
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA busy_timeout=5000")
            self.conn.executescript(SCHEMA)
            # Lightweight migration for DBs created before timeout_sec existed.
            cols = {row[1] for row in self.conn.execute("PRAGMA table_info(jobs)")}
            if "timeout_sec" not in cols:
                self.conn.execute("ALTER TABLE jobs ADD COLUMN timeout_sec INTEGER")
            # Delivery retries: a job handed to an executor that died before
            # reporting `started` is requeued, at most twice.
            if "retries" not in cols:
                self.conn.execute("ALTER TABLE jobs ADD COLUMN retries INTEGER NOT NULL DEFAULT 0")
            for column, ddl in (
                ("origin", "TEXT"),
                ("request_id", "TEXT"),
                ("requested_by", "TEXT"),
                ("snapshot_json", "TEXT"),
            ):
                if column not in cols:
                    self.conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} {ddl}")
            self.conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            self.conn.commit()

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, tuple(params))
            self.conn.commit()
            return cur

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self.lock:
            self.conn.executemany(sql, rows)
            self.conn.commit()

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self.lock:
            return list(self.conn.execute(sql, tuple(params)).fetchall())

    def one(self, sql: str, params: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self.lock:
            self.conn.close()


def job_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key, new_key in (
        ("argv_json", "argv"),
        ("env_json", "env"),
        ("resources_json", "resources"),
        ("snapshot_json", "snapshot"),
    ):
        raw = d.pop(key, None)
        d[new_key] = json.loads(raw) if raw else None
    return d

"""Executor registry and job hand-off.

Windows `lab-exec` connects over SSH as the `labexec` user, sends
`executor.hello`, then long-polls `executor.next`.  The registry owns
capacity accounting and the cancel flag.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, Optional

from .db import Database, job_to_dict, utcnow


TERMINAL = {"done", "failed", "timeout", "canceled", "lost", "oom"}


@dataclass
class Worker:
    id: str
    host: str
    capacity: Dict[str, int]
    used_cpu: int = 0
    used_gpu: int = 0
    max_jobs: int = 1
    queue: Deque[dict] = field(default_factory=deque)
    current: Optional[str] = None
    last_heartbeat: float = field(default_factory=time.time)
    cancel_requested: bool = False
    version: str = ""
    cond: threading.Condition = field(default_factory=threading.Condition)
    lock: threading.RLock = field(default_factory=threading.RLock)


class ExecutorRegistry:
    def __init__(self, db: Database):
        self.db = db
        self.workers: Dict[str, Worker] = {}
        self.lock = threading.RLock()

    def register(self, worker_id: str, host: str, capacity: Dict[str, Any], version: str = "") -> Worker:
        cap = {
            "cpu_slots": int(capacity.get("cpu_slots", 1)),
            "gpu_slots": int(capacity.get("gpu_slots", 0)),
            "max_jobs": int(capacity.get("max_jobs", 1)),
        }
        with self.lock:
            w = self.workers.get(worker_id)
            if w is None:
                w = Worker(id=worker_id, host=host, capacity=cap, max_jobs=cap["max_jobs"], version=version)
                self.workers[worker_id] = w
            else:
                # Capacity can be refreshed on reconnect, but only when idle.
                if w.current is None and not w.queue:
                    w.capacity = cap
                    w.max_jobs = cap["max_jobs"]
                    # A reconnect means no job is active; drop any stale
                    # accounting left by a dead connection.
                    w.used_cpu = 0
                    w.used_gpu = 0
                w.host = host
                w.version = version
            w.last_heartbeat = time.time()
            self.db.execute(
                """INSERT INTO workers(id, host, last_heartbeat, capacity_json, version, state)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET host=excluded.host,
                     last_heartbeat=excluded.last_heartbeat,
                     capacity_json=excluded.capacity_json,
                     version=excluded.version, state=excluded.state""",
                (worker_id, host, utcnow(), json.dumps(cap), version, "online"),
            )
        return w

    def heartbeat(self, worker_id: str, info: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            w = self.workers.get(worker_id)
            if not w:
                return {"ok": False, "error": "unknown worker"}
            w.last_heartbeat = time.time()
            if info.get("pid") is not None and w.current:
                self.db.execute(
                    "UPDATE jobs SET pid=? WHERE id=? AND state='running'",
                    (int(info["pid"]), w.current),
                )
            cancel = bool(w.cancel_requested)
            if w.current:
                row = self.db.one("SELECT state FROM jobs WHERE id=?", (w.current,))
                if row and row["state"] == "canceled":
                    cancel = True
            return {"ok": True, "cancel": cancel, "job_id": w.current}

    def next_job(self, worker_id: str, timeout: float = 30.0) -> Optional[dict]:
        deadline = time.time() + max(0.0, timeout)
        with self.lock:
            w = self.workers.get(worker_id)
            if not w:
                return None
            w.last_heartbeat = time.time()
        while True:
            with w.cond:
                if w.queue:
                    job = w.queue.popleft()
                    w.current = job["id"]
                    w.cancel_requested = False
                    self.db.execute(
                        "UPDATE jobs SET state='running', started_at=? WHERE id=?",
                        (utcnow(), job["id"]),
                    )
                    return job
                remaining = deadline - time.time()
                if remaining <= 0:
                    return None
                w.cond.wait(min(1.0, remaining))

    def assign(self, job: dict) -> Optional[str]:
        """Try to place a job on an idle worker.  Returns worker_id or None."""
        res = job.get("resources") or {}
        cpu = int(res.get("cpu_slots", 1))
        gpu = int(res.get("gpu", 0))
        with self.lock:
            for w in self.workers.values():
                # Never place work on a worker that has stopped heartbeating.
                if time.time() - w.last_heartbeat > 60.0:
                    continue
                if w.current is not None or w.queue:
                    continue
                if w.used_cpu + cpu > w.capacity["cpu_slots"]:
                    continue
                if w.used_gpu + gpu > w.capacity["gpu_slots"]:
                    continue
                if len(w.queue) + (1 if w.current else 0) >= w.max_jobs:
                    continue
                w.used_cpu += cpu
                w.used_gpu += gpu
                w.queue.append(job)
                self.db.execute(
                    "UPDATE jobs SET state='admitted', admitted_at=?, worker_id=? WHERE id=?",
                    (utcnow(), w.id, job["id"]),
                )
                with w.cond:
                    w.cond.notify_all()
                return w.id
        return None

    def release(self, worker_id: str, job_id: str) -> None:
        with self.lock:
            w = self.workers.get(worker_id)
            if not w:
                return
            row = self.db.one("SELECT resources_json FROM jobs WHERE id=?", (job_id,))
            if row and row["resources_json"]:
                res = json.loads(row["resources_json"])
                w.used_cpu = max(0, w.used_cpu - int(res.get("cpu_slots", 1)))
                w.used_gpu = max(0, w.used_gpu - int(res.get("gpu", 0)))
            if w.current == job_id:
                w.current = None
            w.cancel_requested = False
            with w.cond:
                w.cond.notify_all()

    def cancel(self, job_id: str) -> str:
        """Mark a job canceled.  Returns 'queued-removed' / 'cancel-requested' / 'not-found'."""
        with self.lock:
            for w in self.workers.values():
                for i, j in enumerate(list(w.queue)):
                    if j["id"] == job_id:
                        del w.queue[i]
                        self.db.execute(
                            "UPDATE jobs SET state='canceled', ended_at=? WHERE id=?",
                            (utcnow(), job_id),
                        )
                        return "queued-removed"
                if w.current == job_id:
                    w.cancel_requested = True
                    self.db.execute(
                        "UPDATE jobs SET state='canceled', ended_at=? WHERE id=?",
                        (utcnow(), job_id),
                    )
                    return "cancel-requested"
        return "not-found"

    def finish(
        self,
        worker_id: str,
        job_id: str,
        state: str,
        exit_code: Optional[int],
        error: str = "",
        peak_rss_mb: Optional[int] = None,
        gpu_sec: Optional[int] = None,
    ) -> None:
        state = state if state in TERMINAL else "failed"
        self.db.execute(
            """UPDATE jobs SET state=?, exit_code=?, ended_at=?, error=?,
                               peak_rss_mb=?, gpu_sec=?
               WHERE id=?""",
            (state, exit_code, utcnow(), error, peak_rss_mb, gpu_sec, job_id),
        )
        self.release(worker_id, job_id)

    def mark_offline(self, worker_id: str) -> None:
        with self.lock:
            w = self.workers.get(worker_id)
            if w:
                w.last_heartbeat = 0
        self.db.execute("UPDATE workers SET state='offline' WHERE id=?", (worker_id,))

    def reap_stale(self, timeout: float = 60.0) -> dict:
        """Release workers that stopped heartbeating.

        A current job is marked `lost`; jobs still queued on that worker go
        back to `queued` so the scheduler can place them elsewhere.
        """
        now = time.time()
        lost: list[str] = []
        requeued: list[str] = []
        with self.lock:
            for w in list(self.workers.values()):
                if now - w.last_heartbeat <= timeout:
                    continue
                if w.current:
                    job_id = w.current
                    self.db.execute(
                        "UPDATE jobs SET state='lost', ended_at=?, error=? WHERE id=?",
                        (utcnow(), "executor heartbeat timeout", job_id),
                    )
                    lost.append(job_id)
                    self.release(w.id, job_id)
                while w.queue:
                    job = w.queue.popleft()
                    self.db.execute(
                        "UPDATE jobs SET state='queued', worker_id=NULL, admitted_at=NULL WHERE id=?",
                        (job["id"],),
                    )
                    requeued.append(job["id"])
                # The worker is dead: its in-memory accounting is no longer
                # trustworthy.  Without this, used_cpu leaks and the scheduler
                # refuses to place new jobs (observed: stuck at 28/28).
                w.used_cpu = 0
                w.used_gpu = 0
                w.current = None
                with w.cond:
                    w.cond.notify_all()
        return {"lost": lost, "requeued": requeued}

    def reconcile(self, worker_id: str, running: list[dict]) -> list[str]:
        """Mark DB jobs as lost if the executor no longer has them."""
        running_ids = {str(j.get("job_id")) for j in running if j.get("job_id")}
        lost = []
        rows = self.db.query(
            "SELECT id FROM jobs WHERE worker_id=? AND state='running'", (worker_id,)
        )
        for row in rows:
            if row["id"] not in running_ids:
                self.db.execute(
                    "UPDATE jobs SET state='lost', ended_at=?, error='executor lost job' WHERE id=?",
                    (utcnow(), row["id"]),
                )
                lost.append(row["id"])
        return lost

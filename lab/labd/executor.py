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
    # Bumped on every reconnect.  An old connection's long-poll thread must not
    # pop jobs for a session that no longer exists: it would hand the job to a
    # dead socket while the live connection waits (observed as "running" with no
    # pid and `next returned job=False`).
    session: int = 0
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
                w.session = 1
                self.workers[worker_id] = w
            else:
                w.session += 1
                # A job this worker was given but never acknowledged (`pid IS NULL`)
                # died with the old connection.  Requeue it instead of stranding it
                # as `running`/`lost`: this is what saved nothing in the 5 MB drill
                # where the executor was killed right after delivery.
                stale_current = w.current
                # A reconnect means a new executor session.  Jobs it had queued were
                # never started: put them back in the DB queue.  A delivered job is
                # requeued only if it was never acknowledged (pid IS NULL) — one that
                # did start keeps its row and is resolved by `reconcile`.
                with w.cond:
                    while w.queue:
                        queued = w.queue.popleft()
                        self.db.execute(
                            """UPDATE jobs SET state='queued', worker_id=NULL, admitted_at=NULL
                               WHERE id=? AND state='admitted'""",
                            (queued["id"],),
                        )
                    w.current = None
                    w.used_cpu = 0
                    w.used_gpu = 0
                    w.cancel_requested = False
                    w.capacity = cap
                    w.max_jobs = cap["max_jobs"]
                if stale_current:
                    if not self._requeue_unacked(stale_current):
                        # It reported `started` but the session that owned it is gone:
                        # the process died with that session (a live executor never
                        # reconnects mid-job), so its outcome is unknown.
                        self.db.execute(
                            """UPDATE jobs SET state='lost', ended_at=?, error='executor session ended'
                               WHERE id=? AND state='running'""",
                            (utcnow(), stale_current),
                        )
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

    def next_job(self, worker_id: str, timeout: float = 30.0, session: Optional[int] = None) -> Optional[dict]:
        deadline = time.time() + max(0.0, timeout)
        with self.lock:
            w = self.workers.get(worker_id)
            if not w:
                return None
            w.last_heartbeat = time.time()
        while True:
            with w.cond:
                # A newer connection took over: stop serving this one instead of
                # racing it for the next job.
                if session is not None and w.session != int(session):
                    return None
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
                # Queue mutation, capacity accounting and the DB update must be one
                # critical section: `cancel` also holds `w.cond`, so a job can never
                # be enqueued after being canceled (or have its queue index shift).
                with w.cond:
                    w.used_cpu += cpu
                    w.used_gpu += gpu
                    w.queue.append(job)
                    self.db.execute(
                        "UPDATE jobs SET state='admitted', admitted_at=?, worker_id=? WHERE id=?",
                        (utcnow(), w.id, job["id"]),
                    )
                    w.cond.notify_all()
                return w.id
        return None

    def _requeue_unacked(self, job_id: str) -> bool:
        """Requeue a job that was delivered but never reported `started`.

        `pid IS NULL` means the executor died at/just after delivery.  Bounded by
        `retries < 2` so a job that keeps killing its executor cannot loop forever.
        Returns True if the row was requeued.
        """
        cur = self.db.execute(
            """UPDATE jobs SET state='queued', worker_id=NULL, admitted_at=NULL,
                               started_at=NULL, retries=retries+1,
                               error='requeued: executor died before reporting started'
               WHERE id=? AND state='running' AND pid IS NULL AND retries < 2""",
            (job_id,),
        )
        return cur.rowcount > 0

    def release(self, worker_id: str, job_id: str) -> None:
        with self.lock:
            w = self.workers.get(worker_id)
            if not w:
                return
            row = self.db.one("SELECT resources_json FROM jobs WHERE id=?", (job_id,))
            with w.cond:
                if row and row["resources_json"]:
                    res = json.loads(row["resources_json"])
                    w.used_cpu = max(0, w.used_cpu - int(res.get("cpu_slots", 1)))
                    w.used_gpu = max(0, w.used_gpu - int(res.get("gpu", 0)))
                if w.current == job_id:
                    w.current = None
                w.cancel_requested = False
                w.cond.notify_all()

    def cancel(self, job_id: str) -> str:
        """Mark a job canceled.  Returns 'queued-removed' / 'cancel-requested' / 'not-found'."""
        with self.lock:
            for w in self.workers.values():
                with w.cond:
                    target = next((j for j in w.queue if j["id"] == job_id), None)
                    if target is not None:
                        # Rebuild instead of deleting by index: `next_job` pops from the
                        # same deque, so an index captured before the pop would delete
                        # the wrong job (and leave the canceled one still queued).
                        keep = [x for x in w.queue if x is not target]
                        w.queue.clear()
                        w.queue.extend(keep)
                        # Queued jobs already reserved capacity in `assign`; give it back
                        # or repeated cancels leak slots until the scheduler stops.
                        res = target.get("resources") or {}
                        w.used_cpu = max(0, w.used_cpu - int(res.get("cpu_slots", 1)))
                        w.used_gpu = max(0, w.used_gpu - int(res.get("gpu", 0)))
                        self.db.execute(
                            """UPDATE jobs SET state='canceled', ended_at=?
                               WHERE id=? AND state IN ('admitted','queued')""",
                            (utcnow(), job_id),
                        )
                        return "queued-removed"
                if w.current == job_id:
                    with w.cond:
                        w.cancel_requested = True
                    self.db.execute(
                        "UPDATE jobs SET state='canceled', ended_at=? WHERE id=? AND state='running'",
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
    ) -> dict:
        state = state if state in TERMINAL else "failed"
        with self.lock:
            row = self.db.one("SELECT state, worker_id FROM jobs WHERE id=?", (job_id,))
            if not row:
                return {"ok": False, "error": "unknown job"}
            # Only the worker that owns the job may finish it; otherwise a second
            # registered worker (same executor account) can rewrite anyone's job.
            if row["worker_id"] != worker_id:
                return {"ok": False, "error": "not your job"}
            # Cancel is a user decision: a late completion must not flip it to done.
            # The real exit code is still recorded for diagnostics.
            if row["state"] == "canceled" and state != "canceled":
                state = "canceled"
            self.db.execute(
                """UPDATE jobs SET state=?, exit_code=?, ended_at=?, error=?,
                                   peak_rss_mb=?, gpu_sec=?
                   WHERE id=?""",
                (state, exit_code, utcnow(), error, peak_rss_mb, gpu_sec, job_id),
            )
        self.release(worker_id, job_id)
        return {"ok": True}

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
                current = w.current
                if current:
                    if self._requeue_unacked(current):
                        requeued.append(current)
                    else:
                        self.db.execute(
                            "UPDATE jobs SET state='lost', ended_at=?, error=? WHERE id=?",
                            (utcnow(), "executor heartbeat timeout", current),
                        )
                        lost.append(current)
                    self.release(w.id, current)
                with w.cond:
                    # Queue mutation shares `w.cond` with next_job/assign/cancel;
                    # otherwise a pop and a requeue can interleave and drop a job.
                    while w.queue:
                        job = w.queue.popleft()
                        self.db.execute(
                            """UPDATE jobs SET state='queued', worker_id=NULL, admitted_at=NULL
                               WHERE id=?""",
                            (job["id"],),
                        )
                        requeued.append(job["id"])
                    # The worker is dead: its in-memory accounting is no longer
                    # trustworthy.  Without this, used_cpu leaks and the scheduler
                    # refuses to place new jobs (observed: stuck at 28/28).
                    w.used_cpu = 0
                    w.used_gpu = 0
                    w.current = None
                    w.cond.notify_all()
        return {"lost": lost, "requeued": requeued}

    def reconcile_startup(self) -> dict:
        """Repair in-flight state after labd itself restarted.

        Queue and worker bindings live only in memory, so a restart loses them.
        `admitted` jobs were never handed to a process: put them back in the
        queue.  `running` jobs may still be alive in an executor that survived
        the restart, so mark them `lost` (outcome unknown) instead of guessing;
        the executor's next `reconcile` adopts them back if it still has them.
        """
        requeued = self.db.execute(
            """UPDATE jobs SET state='queued', worker_id=NULL, admitted_at=NULL
               WHERE state='admitted'"""
        ).rowcount
        # Jobs delivered but never acknowledged also go back to the queue: the
        # previous process died before the executor could report `started`.
        requeued += self.db.execute(
            """UPDATE jobs SET state='queued', worker_id=NULL, admitted_at=NULL,
                               started_at=NULL, retries=retries+1,
                               error='requeued: labd restarted before started'
               WHERE state='running' AND pid IS NULL AND retries < 2"""
        ).rowcount
        orphaned = self.db.execute(
            """UPDATE jobs SET state='lost', ended_at=?, error=?
               WHERE state='running'""",
            (utcnow(), "labd restarted; awaiting executor report"),
        ).rowcount
        return {"requeued": requeued, "orphaned": orphaned}

    def reconcile(self, worker_id: str, running: list[dict]) -> dict:
        """Reconcile the executor's live job list with the DB.

        Jobs the executor still has are adopted back from `lost` and rebound to
        the worker (this is how a labd restart stops losing live jobs).  Jobs the
        DB thinks are running on this worker but the executor no longer has are
        marked `lost`.  A canceled job is never resurrected.
        """
        reported: Dict[str, Any] = {}
        for item in running:
            job_id = item.get("job_id")
            if job_id:
                reported[str(job_id)] = item.get("pid")

        adopted: list[str] = []
        lost: list[str] = []
        with self.lock:
            w = self.workers.get(worker_id)
            for job_id, pid in reported.items():
                row = self.db.one(
                    "SELECT state, worker_id, resources_json FROM jobs WHERE id=?", (job_id,)
                )
                if not row or row["worker_id"] != worker_id:
                    continue
                if row["state"] == "canceled":
                    continue
                self.db.execute(
                    """UPDATE jobs SET state='running', ended_at=NULL, error='', pid=?
                       WHERE id=?""",
                    (int(pid) if pid is not None else None, job_id),
                )
                if w is not None:
                    with w.cond:
                        if w.current is None:
                            w.current = job_id
                            res = json.loads(row["resources_json"] or "{}")
                            w.used_cpu += int(res.get("cpu_slots", 1))
                            w.used_gpu += int(res.get("gpu", 0))
                adopted.append(job_id)

            rows = self.db.query(
                "SELECT id FROM jobs WHERE worker_id=? AND state='running'", (worker_id,)
            )
            for row in rows:
                if row["id"] in reported:
                    continue
                self.db.execute(
                    "UPDATE jobs SET state='lost', ended_at=?, error='executor lost job' WHERE id=?",
                    (utcnow(), row["id"]),
                )
                lost.append(row["id"])
        return {"adopted": adopted, "lost": lost}

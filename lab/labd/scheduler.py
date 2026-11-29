"""Fair-share FIFO scheduler.

Borrows Slurm's ideas (resource classes, fair share, backfill) without the
operational weight.  There is no preemption: a running job is never killed
to make room for another.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from .db import Database, job_to_dict, utcnow
from .events import EventBus
from .executor import ExecutorRegistry

TERMINAL = {"done", "failed", "timeout", "canceled", "lost", "oom"}
DEFAULT_EST = {
    "interactive": 300,
    "cpu": 1800,
    "gpu": 3600,
    "batch": 7200,
    "io": 900,
}


def estimate_sec(job: dict) -> int:
    if job.get("est_sec"):
        return int(job["est_sec"])
    return DEFAULT_EST.get(str(job.get("class", "cpu")), 1800)


class Scheduler(threading.Thread):
    def __init__(self, db: Database, events: EventBus, registry: ExecutorRegistry, config=None):
        super().__init__(daemon=True, name="labd-scheduler")
        self.db = db
        self.events = events
        self.registry = registry
        # Optional: retention needs the config; unit tests construct without it.
        self.config = config
        self._last_janitor = 0.0
        self._wake = threading.Event()
        self._stop_event = threading.Event()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake.set()

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick()
            except Exception:
                # Keep the scheduler alive; the error is visible in labd.log.
                import logging

                logging.getLogger("labd.scheduler").exception("tick failed")
            self._wake.wait(2.0)
            self._wake.clear()

    def _janitor(self) -> None:
        """Delete old terminal jobs + logs and old events (at most every 5 min).

        Never touches queued/admitted/running rows, and not `lost` either: a lost
        job can still be adopted back when its executor reports it.  The audit
        table is deliberately excluded - it is the evidence log.
        """
        if self.config is None:
            return
        now = time.time()
        if now - self._last_janitor < 300:
            return
        self._last_janitor = now
        ret = getattr(self.config, "retention", None) or {}
        jobs_days = int(ret.get("jobs_days", 0) or 0)
        events_days = int(ret.get("events_days", 0) or 0)
        keep_last = max(0, int(ret.get("keep_last", 0) or 0))

        if jobs_days > 0:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=jobs_days)).isoformat(timespec="seconds")
            rows = self.db.query(
                """SELECT id, log_path FROM jobs
                   WHERE state IN ('done','failed','timeout','canceled','oom')
                     AND ended_at IS NOT NULL AND ended_at < ?
                     AND id NOT IN (SELECT id FROM jobs ORDER BY submitted_at DESC LIMIT ?)""",
                (cutoff, keep_last),
            )
            for row in rows:
                if row["log_path"]:
                    try:
                        os.remove(row["log_path"])
                    except OSError:
                        pass
                self.db.execute("DELETE FROM jobs WHERE id=?", (row["id"],))
            if rows:
                import logging

                logging.getLogger("labd.scheduler").info("retention: deleted %d old jobs", len(rows))

        if events_days > 0:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=events_days)).isoformat(timespec="seconds")
            self.db.execute("DELETE FROM events WHERE ts < ?", (cutoff,))

    def tick(self) -> None:
        self._janitor()
        for job_id in self.registry.reap_stale().get("lost", []):
            self.events.emit(None, "job.lost", {"job_id": job_id}, job_id)
        rows = self.db.query(
            "SELECT * FROM jobs WHERE state='queued' ORDER BY submitted_at ASC"
        )
        if not rows:
            return
        jobs = [job_to_dict(r) for r in rows]
        scores = self._fairshare_scores()
        jobs.sort(
            key=lambda j: (
                -int(j.get("priority", 0)),
                scores.get(int(j["uid"]), 0),
                j.get("submitted_at", ""),
            )
        )
        for job in jobs:
            worker_id = self.registry.assign(job)
            if not worker_id:
                continue
            self.events.emit(
                int(job["uid"]),
                "job.admitted",
                {"job_id": job["id"], "worker": worker_id, "state": "admitted"},
                job["id"],
            )

    def _fairshare_scores(self) -> Dict[int, float]:
        """Lower score = served first.  7-day estimated CPU-seconds / weight."""
        rows = self.db.query(
            """SELECT j.uid, COALESCE(SUM(j.est_sec), 0) AS total
               FROM jobs j
               WHERE j.state NOT IN ('done','failed','timeout','canceled','lost','oom')
               GROUP BY j.uid"""
        )
        weights = {
            r["uid"]: float(r["weight"])
            for r in self.db.query("SELECT uid, weight FROM users")
        }
        return {
            int(r["uid"]): float(r["total"]) / max(0.1, weights.get(int(r["uid"]), 1.0))
            for r in rows
        }

    def eta_seconds(self, job_id: str) -> Optional[int]:
        job = self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if not job:
            return None
        if job["state"] in TERMINAL:
            return 0
        if job["state"] in ("running", "admitted"):
            return estimate_sec(dict(job))
        ahead = self.db.query(
            """SELECT * FROM jobs
               WHERE state IN ('queued','admitted','running')
                 AND submitted_at < ?
               ORDER BY submitted_at ASC""",
            (job["submitted_at"],),
        )
        total = sum(estimate_sec(dict(r)) for r in ahead)
        # If there is an idle worker, the job may start immediately.
        if not any(w.current for w in self.registry.workers.values()):
            total = 0
        return int(total)

    def cancel(self, job_id: str) -> str:
        result = self.registry.cancel(job_id)
        if result == "not-found":
            row = self.db.one("SELECT state FROM jobs WHERE id=?", (job_id,))
            if row and row["state"] in TERMINAL:
                return "already-terminal"
            self.db.execute(
                "UPDATE jobs SET state='canceled', ended_at=? WHERE id=?",
                (utcnow(), job_id),
            )
            result = "db-marker"
        self.events.emit(None, "job.canceled", {"job_id": job_id}, job_id)
        return result

    def requeue(self, job_id: str) -> bool:
        row = self.db.one("SELECT state FROM jobs WHERE id=?", (job_id,))
        if not row:
            return False
        self.db.execute(
            "UPDATE jobs SET state='queued', started_at=NULL, ended_at=NULL, "
            "exit_code=NULL, worker_id=NULL, pid=NULL, error=NULL WHERE id=?",
            (job_id,),
        )
        self.events.emit(None, "job.queued", {"job_id": job_id}, job_id)
        self.wake()
        return True

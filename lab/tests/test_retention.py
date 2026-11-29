"""Retention janitor: old terminal jobs/logs and events are pruned; live ones are not."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from labd.config import Config
from labd.db import Database, utcnow
from labd.events import EventBus
from labd.executor import ExecutorRegistry
from labd.scheduler import Scheduler

OLD = "2000-01-01T00:00:00+00:00"


class RetentionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "labd.db"))
        self.registry = ExecutorRegistry(self.db)
        cfg = Config()
        cfg.retention = {"jobs_days": 1, "events_days": 1, "keep_last": 1}
        self.sched = Scheduler(self.db, EventBus(self.db), self.registry, cfg)
        self.log_old = os.path.join(self.tmp.name, "j-old.log")
        with open(self.log_old, "w", encoding="utf-8") as f:
            f.write("old output")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _insert(self, job_id, state, ended_at, submitted_at, log_path=None):
        self.db.execute(
            """INSERT INTO jobs(id, uid, class, kind, argv_json, cwd, resources_json,
                               state, submitted_at, ended_at, est_sec, log_path)
               VALUES(?,1002,'cpu','python','["py","a.py"]','D:\\\\x','{}',?,?,?,600,?)""",
            (job_id, state, submitted_at, ended_at, log_path),
        )

    def test_prunes_old_terminal_but_keeps_live_and_recent(self):
        self._insert("j-old", "done", OLD, OLD, self.log_old)
        self._insert("j-new", "done", utcnow(), utcnow())
        self._insert("j-run", "running", OLD, OLD)
        self._insert("j-lost", "lost", OLD, OLD)
        self.db.execute(
            "INSERT INTO events(ts, uid, type, job_id, payload_json) VALUES(?,?,?,?,?)",
            (OLD, None, "job.done", "j-old", "{}"),
        )
        self.db.execute(
            "INSERT INTO events(ts, uid, type, job_id, payload_json) VALUES(?,?,?,?,?)",
            (utcnow(), None, "job.done", "j-new", "{}"),
        )

        self.sched._janitor()

        ids = {r["id"] for r in self.db.query("SELECT id FROM jobs")}
        self.assertNotIn("j-old", ids)
        self.assertIn("j-new", ids)      # protected by keep_last
        self.assertIn("j-run", ids)      # never touch live work
        self.assertIn("j-lost", ids)     # may still be adopted back by reconcile
        self.assertFalse(os.path.exists(self.log_old), "old log file should be removed")
        types = [r["job_id"] for r in self.db.query("SELECT job_id FROM events")]
        self.assertEqual(types, ["j-new"])

    def test_janitor_is_rate_limited(self):
        self._insert("j-old", "done", OLD, OLD)
        self.sched._janitor()
        self._insert("j-old2", "done", OLD, OLD)
        self.sched._janitor()            # < 5 min since the previous run
        ids = {r["id"] for r in self.db.query("SELECT id FROM jobs")}
        self.assertIn("j-old2", ids)


if __name__ == "__main__":
    unittest.main()

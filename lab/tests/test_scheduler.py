import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from labd.db import Database, utcnow
from labd.events import EventBus
from labd.executor import ExecutorRegistry
from labd.scheduler import Scheduler


class SchedulerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "labd.db"))
        self.db.execute("INSERT INTO users(uid,name,role,created) VALUES(1002,'<LAB_USER>','user',?)", (utcnow(),))
        self.events = EventBus(self.db)
        self.registry = ExecutorRegistry(self.db)
        self.registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        self.sched = Scheduler(self.db, self.events, self.registry)
        self._insert("j1", '{"cpu_slots":4,"mem_mb":2048,"gpu":0}')

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _insert(self, job_id, resources):
        self.db.execute(
            """INSERT INTO jobs(id, uid, class, kind, argv_json, cwd, resources_json,
                               state, submitted_at, est_sec)
               VALUES(?,1002,'cpu','python','["py","a.py"]','D:\\\\x',?,'queued',?,600)""",
            (job_id, resources, utcnow()),
        )

    def test_assign_and_finish(self):
        self.sched.tick()
        row = self.db.one("SELECT state, worker_id FROM jobs WHERE id='j1'")
        self.assertEqual(row["state"], "admitted")
        self.assertEqual(row["worker_id"], "w1")
        job = self.registry.next_job("w1", timeout=0.1)
        self.assertEqual(job["id"], "j1")
        self.registry.finish("w1", "j1", "done", 0)
        row = self.db.one("SELECT state, exit_code FROM jobs WHERE id='j1'")
        self.assertEqual(row["state"], "done")
        self.assertEqual(row["exit_code"], 0)
        self.assertIsNone(self.registry.workers["w1"].current)

    def test_cancel_queued(self):
        self._insert("j2", '{"cpu_slots":1,"mem_mb":1024,"gpu":0}')
        self.assertIn(self.sched.cancel("j2"), ("queued-removed", "db-marker"))
        row = self.db.one("SELECT state FROM jobs WHERE id='j2'")
        self.assertEqual(row["state"], "canceled")


if __name__ == "__main__":
    unittest.main()

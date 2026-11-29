"""Recovery / ownership behaviour added in the 2026-11 hardening pass.

Covers the cases that used to hang forever:
  * executor restart within the heartbeat window left a stale `current`
  * labd restart stranded `admitted` / `running` jobs
  * a late completion overwrote a user cancel
  * a different worker could finish / log into someone else's job
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from labd.db import Database, utcnow
from labd.executor import ExecutorRegistry


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "labd.db"))
        self.registry = ExecutorRegistry(self.db)
        self.registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        self._insert("j1", '{"cpu_slots":4,"mem_mb":2048,"gpu":0}')

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _insert(self, job_id, resources, state="queued", worker_id=None):
        self.db.execute(
            """INSERT INTO jobs(id, uid, class, kind, argv_json, cwd, resources_json,
                               state, submitted_at, est_sec, worker_id)
               VALUES(?,1002,'cpu','python','["py","a.py"]','D:\\\\x',?,?,?,600,?)""",
            (job_id, resources, state, utcnow(), worker_id),
        )

    def _start(self, job_id="j1"):
        self.registry.assign({"id": job_id, "resources": {"cpu_slots": 4, "gpu": 0}})
        job = self.registry.next_job("w1", timeout=0.1)
        self.assertEqual(job["id"], job_id)
        return job

    def test_register_resets_stale_session(self):
        self._start()
        self.assertEqual(self.registry.workers["w1"].current, "j1")
        # Same worker_id reconnects (executor restarted in ~5s, so reap_stale never fires).
        self.registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        self.assertIsNone(self.registry.workers["w1"].current)
        self.assertEqual(self.registry.workers["w1"].used_cpu, 0)
        # Delivered but never acknowledged -> requeued for a fresh attempt.
        row = self.db.one("SELECT state, retries FROM jobs WHERE id='j1'")
        self.assertEqual((row["state"], row["retries"]), ("queued", 1))

    def test_reconnect_requeues_unstarted_jobs(self):
        job = {"id": "j1", "resources": {"cpu_slots": 4, "gpu": 0}}
        self.registry.assign(job)                    # admitted + queued in memory
        self.registry.register("w1", "<WORKSTATION>", {})   # reconnect before next_job
        row = self.db.one("SELECT state, worker_id FROM jobs WHERE id='j1'")
        self.assertEqual(row["state"], "queued")
        self.assertIsNone(row["worker_id"])
        self.assertEqual(len(self.registry.workers["w1"].queue), 0)

    def test_reconcile_adopts_live_job_after_labd_restart(self):
        self._start()
        # executor.started arrived before the restart: the job is acked (pid set),
        # so it must be kept as "outcome unknown" instead of being requeued.
        self.db.execute("UPDATE jobs SET pid=1111 WHERE id='j1'")
        repaired = self.registry.reconcile_startup()
        self.assertEqual(repaired, {"requeued": 0, "orphaned": 1})
        self.assertEqual(self.db.one("SELECT state FROM jobs WHERE id='j1'")["state"], "lost")

        # A fresh registry (new labd process) plus the executor reporting its live job.
        registry = ExecutorRegistry(self.db)
        registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        result = registry.reconcile("w1", [{"job_id": "j1", "pid": 4242}])
        self.assertEqual(result["adopted"], ["j1"])
        self.assertEqual(result["lost"], [])
        row = self.db.one("SELECT state, pid, error FROM jobs WHERE id='j1'")
        self.assertEqual((row["state"], row["pid"], row["error"]), ("running", 4242, ""))
        self.assertEqual(registry.workers["w1"].current, "j1")
        self.assertEqual(registry.workers["w1"].used_cpu, 4)

    def test_reconcile_never_resurrects_canceled(self):
        self._start()
        self.registry.cancel("j1")
        self.assertEqual(self.db.one("SELECT state FROM jobs WHERE id='j1'")["state"], "canceled")
        self.assertEqual(self.registry.reconcile("w1", [{"job_id": "j1", "pid": 1}])["adopted"], [])
        self.assertEqual(self.db.one("SELECT state FROM jobs WHERE id='j1'")["state"], "canceled")

    def test_reconcile_startup_requeues_admitted(self):
        self._insert("j2", '{"cpu_slots":1,"mem_mb":1024,"gpu":0}', state="admitted", worker_id="w1")
        repaired = self.registry.reconcile_startup()
        self.assertEqual(repaired, {"requeued": 1, "orphaned": 0})
        row = self.db.one("SELECT state, worker_id FROM jobs WHERE id='j2'")
        self.assertEqual(row["state"], "queued")
        self.assertIsNone(row["worker_id"])

    def test_finish_does_not_override_cancel(self):
        self._start()
        self.registry.cancel("j1")
        self.registry.finish("w1", "j1", "done", 0)
        row = self.db.one("SELECT state, exit_code FROM jobs WHERE id='j1'")
        self.assertEqual(row["state"], "canceled")
        self.assertEqual(row["exit_code"], 0)

    def test_finish_rejects_foreign_worker(self):
        self._start()
        res = self.registry.finish("w2", "j1", "done", 0)
        self.assertFalse(res["ok"])
        self.assertEqual(self.db.one("SELECT state FROM jobs WHERE id='j1'")["state"], "running")

    def test_old_session_cannot_take_job(self):
        w = self.registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        old_session = w.session
        w2 = self.registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        self.assertGreater(w2.session, old_session)

        self.registry.assign({"id": "j1", "resources": {"cpu_slots": 1, "gpu": 0}})
        # The half-dead old connection must not pop the job and write it to its
        # closed socket; the live session gets it.
        self.assertIsNone(self.registry.next_job("w1", timeout=0.2, session=old_session))
        job = self.registry.next_job("w1", timeout=0.2, session=w2.session)
        self.assertEqual(job["id"], "j1")

    def test_next_job_without_session_is_legacy_compatible(self):
        self.registry.assign({"id": "j1", "resources": {"cpu_slots": 1, "gpu": 0}})
        job = self.registry.next_job("w1", timeout=0.2)
        self.assertEqual(job["id"], "j1")

    def test_unacked_delivery_is_requeued_on_reconnect(self):
        self._start()                     # delivered, but `started` never reported
        self.registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        row = self.db.one("SELECT state, retries, worker_id FROM jobs WHERE id='j1'")
        self.assertEqual((row["state"], row["retries"], row["worker_id"]), ("queued", 1, None))

    def test_acked_delivery_is_not_requeued(self):
        self._start()
        self.db.execute("UPDATE jobs SET pid=1234 WHERE id='j1'")   # executor.started arrived
        self.registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        # A live executor never reconnects mid-job, so the owning session died with it.
        self.assertEqual(self.db.one("SELECT state FROM jobs WHERE id='j1'")["state"], "lost")

    def test_unacked_requeue_is_bounded(self):
        self._start()
        self.db.execute("UPDATE jobs SET retries=2 WHERE id='j1'")
        self.registry.register("w1", "<WORKSTATION>", {"cpu_slots": 8, "gpu_slots": 1, "max_jobs": 1})
        # Retry budget exhausted: do not requeue again; the session is gone, so the
        # outcome is unknown and the job is marked lost.
        row = self.db.one("SELECT state, retries FROM jobs WHERE id='j1'")
        self.assertEqual((row["state"], row["retries"]), ("lost", 2))

    def test_reap_stale_requeues_unacked_job(self):
        self._start()
        self.registry.workers["w1"].last_heartbeat = 0
        result = self.registry.reap_stale(timeout=1)
        self.assertIn("j1", result["requeued"])
        row = self.db.one("SELECT state, retries FROM jobs WHERE id='j1'")
        self.assertEqual((row["state"], row["retries"]), ("queued", 1))

    def test_cancel_queued_releases_capacity(self):
        self.registry.assign({"id": "j1", "resources": {"cpu_slots": 4, "gpu": 0}})
        self.assertEqual(self.registry.workers["w1"].used_cpu, 4)
        self.assertEqual(self.registry.cancel("j1"), "queued-removed")
        self.assertEqual(self.registry.workers["w1"].used_cpu, 0)
        self.assertEqual(len(self.registry.workers["w1"].queue), 0)


if __name__ == "__main__":
    unittest.main()

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from labd.db import Database, job_to_dict, utcnow


class DbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "labd.db"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_schema(self):
        tables = {
            r["name"]
            for r in self.db.query("SELECT name FROM sqlite_master WHERE type='table'")
        }
        for name in ("users", "jobs", "events", "workers", "audit", "usage"):
            self.assertIn(name, tables)

    def test_job_roundtrip(self):
        self.db.execute(
            "INSERT INTO users(uid, name, role, created) VALUES(1002,'tester','user',?)",
            (utcnow(),),
        )
        self.db.execute(
            """INSERT INTO jobs(id, uid, class, kind, argv_json, cwd, resources_json,
                               state, submitted_at)
               VALUES('j1',1002,'cpu','python','["py","a.py"]','D:\\\\x','{"cpu_slots":1}',
                      'queued',?)""",
            (utcnow(),),
        )
        job = job_to_dict(self.db.one("SELECT * FROM jobs WHERE id='j1'"))
        self.assertEqual(job["argv"], ["py", "a.py"])
        self.assertEqual(job["resources"]["cpu_slots"], 1)

    def test_operator_columns_exist(self):
        columns = {row["name"] for row in self.db.query("PRAGMA table_info(jobs)")}
        for column in ("origin", "request_id", "requested_by", "snapshot_json"):
            self.assertIn(column, columns)

    def test_snapshot_column_maps_to_snapshot(self):
        self.db.execute(
            """INSERT INTO jobs(id, uid, class, kind, argv_json, cwd, resources_json,
                               state, submitted_at, snapshot_json)
               VALUES('j2',1002,'cpu','win_exec','["whoami.exe"]','D:/x','{"cpu_slots":1}',
                      'queued',?, '{"paths":["D:/x"],"auto_rollback":true}')""",
            (utcnow(),),
        )
        job = job_to_dict(self.db.one("SELECT * FROM jobs WHERE id='j2'"))
        self.assertEqual(job["snapshot"]["paths"], ["D:/x"])
        self.assertTrue(job["snapshot"]["auto_rollback"])


if __name__ == "__main__":
    unittest.main()

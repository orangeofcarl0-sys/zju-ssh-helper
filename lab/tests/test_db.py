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
            "INSERT INTO users(uid, name, role, created) VALUES(1002,'<LAB_USER>','user',?)",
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


if __name__ == "__main__":
    unittest.main()

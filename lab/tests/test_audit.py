import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from labd import audit
from labd.db import Database


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "labd.db"))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_chain_ok_and_tamper_detected(self):
        audit.append(self.db, 1002, "job.submit", "j1", "allow", "queued", {"a": 1})
        audit.append(self.db, 1002, "job.cancel", "j1", "allow", "canceled", {})
        self.assertTrue(audit.verify(self.db)["ok"])
        self.db.execute("UPDATE audit SET result='tampered' WHERE seq=1")
        self.assertFalse(audit.verify(self.db)["ok"])


if __name__ == "__main__":
    unittest.main()

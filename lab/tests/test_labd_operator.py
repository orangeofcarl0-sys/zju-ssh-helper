"""Tests for labd operator role sync."""
import os
import sys
import tempfile
import unittest
from collections import namedtuple
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from labd import auth
from labd.db import Database


FakePw = namedtuple("FakePw", "pw_name pw_uid")


class OperatorRoleTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "labd auth uses pwd/grp; covered on Linux CI")
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(os.path.join(self.tmp.name, "labd.db"))

    @unittest.skipIf(os.name == "nt", "labd auth uses pwd/grp; covered on Linux CI")
    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    @unittest.skipIf(os.name == "nt", "labd auth uses pwd/grp; covered on Linux CI")
    def test_operator_users_get_operator_role(self):
        entries = [
            FakePw("admin", 1000),
            FakePw("labops", 1001),
            FakePw("alice", 1002),
            FakePw("labexec", 999),
        ]
        with mock.patch("labd.auth.pwd.getpwall", return_value=entries), \
             mock.patch("labd.auth.labusers_members", return_value={"alice"}):
            auth.sync_users(self.db, admin_uid=1000, executor_name="labexec",
                            operator_users=["labops"])
        self.assertEqual(auth.role_of(self.db, 1000), "admin")
        self.assertEqual(auth.role_of(self.db, 1001), "operator")
        self.assertEqual(auth.role_of(self.db, 1002), "user")
        self.assertEqual(auth.role_of(self.db, 999), "executor")


if __name__ == "__main__":
    unittest.main()

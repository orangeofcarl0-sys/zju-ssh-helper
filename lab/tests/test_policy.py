import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from labd.config import Config
from labd.policy import validate_submit


class PolicyTest(unittest.TestCase):
    def setUp(self):
        # /mnt/d/lab-data derives D:\lab-data, exercising the legacy fallback
        # for configs that only had lab_root.  No real workstation paths.
        self.cfg = Config(lab_root="/mnt/d/lab-data")
        self.user = {"uid": 1002, "name": "tester", "role": "user"}

    def base(self, **over):
        params = {
            "kind": "python",
            "argv": [r"D:\Python\python.exe", r"D:\lab-data\tester\a.py"],
            "cwd": r"D:\lab-data\tester",
            "class": "cpu",
            "timeout_sec": 600,
            "resources": {"cpu_slots": 4, "mem_mb": 4096, "gpu": 0},
        }
        params.update(over)
        return params

    def test_python_ok(self):
        d = validate_submit(self.user, self.base(), self.cfg)
        self.assertTrue(d.allow, d.reasons)
        self.assertEqual(d.normalized["class"], "cpu")

    def test_shell_denied_for_user(self):
        d = validate_submit(self.user, self.base(kind="shell", argv=["cmd.exe", "/c", "dir"]), self.cfg)
        self.assertFalse(d.allow)
        self.assertIn("shell", " ".join(d.reasons))

    def test_cwd_outside_denied(self):
        d = validate_submit(self.user, self.base(cwd="/etc"), self.cfg)
        self.assertFalse(d.allow)

    def test_cross_user_warn(self):
        d = validate_submit(
            self.user,
            self.base(cwd=r"D:\lab-data\LZY", argv=[r"D:\Python\python.exe", r"D:\lab-data\LZY\a.py"]),
            self.cfg,
        )
        self.assertTrue(d.allow)
        self.assertEqual(d.decision, "warn")

    def test_bad_matlab_exe(self):
        d = validate_submit(self.user, self.base(kind="matlab", argv=[r"C:\evil\matlab.exe"]), self.cfg)
        self.assertFalse(d.allow)


    def test_win_exec_operator_allowed(self):
        operator = {"uid": 1003, "name": "labops", "role": "operator"}
        d = validate_submit(
            operator,
            self.base(
                kind="win_exec",
                argv=[r"C:\Windows\System32\whoami.exe"],
                origin="labops-agent",
                request_id="req-1",
                requested_by="tester",
                snapshot_paths=[r"D:\lab-data\tester"],
                snapshot_max_bytes=1024 * 1024,
                snapshot_auto_rollback=True,
            ),
            self.cfg,
        )
        self.assertTrue(d.allow, d.reasons)
        self.assertEqual(d.normalized["origin"], "labops-agent")
        self.assertEqual(d.normalized["snapshot"]["auto_rollback"], True)

    def test_win_exec_denied_for_plain_user(self):
        d = validate_submit(
            self.user,
            self.base(kind="win_exec", argv=[r"C:\Windows\System32\whoami.exe"]),
            self.cfg,
        )
        self.assertFalse(d.allow)

    def test_win_exec_rejects_shell_and_unknown_exe(self):
        operator = {"uid": 1003, "name": "labops", "role": "operator"}
        shell = validate_submit(
            operator,
            self.base(kind="win_exec", argv=[r"C:\Windows\System32\cmd.exe", "/c", "dir"]),
            self.cfg,
        )
        self.assertFalse(shell.allow)
        unknown = validate_submit(
            operator,
            self.base(kind="win_exec", argv=[r"C:\temp\evil.exe"]),
            self.cfg,
        )
        self.assertFalse(unknown.allow)

    def test_win_exec_rejects_snapshot_outside_cwd_and_env(self):
        operator = {"uid": 1003, "name": "labops", "role": "operator"}
        outside = validate_submit(
            operator,
            self.base(
                kind="win_exec",
                argv=[r"C:\Windows\System32\whoami.exe"],
                snapshot_paths=[r"D:\lab-data\other"],
            ),
            self.cfg,
        )
        self.assertFalse(outside.allow)
        with_env = validate_submit(
            operator,
            self.base(
                kind="win_exec",
                argv=[r"C:\Windows\System32\whoami.exe"],
                env={"PATH": r"D:\evil"},
            ),
            self.cfg,
        )
        self.assertFalse(with_env.allow)

    def test_python_snapshot_pip_target_stays_in_cwd(self):
        operator = {"uid": 1003, "name": "labops", "role": "operator"}
        snapshot = {
            "snapshot_paths": [r"D:\lab-data\tester"],
            "snapshot_max_bytes": 1024 * 1024,
            "snapshot_auto_rollback": True,
        }
        ok = validate_submit(
            operator,
            self.base(
                argv=[r"D:\Python\python.exe", "-m", "pip", "install", "--target", "py", "six"],
                **snapshot,
            ),
            self.cfg,
        )
        self.assertTrue(ok.allow, ok.reasons)
        outside = validate_submit(
            operator,
            self.base(
                argv=[r"D:\Python\python.exe", "-m", "pip", "install", "--target", r"D:\lab-data\other\py", "six"],
                **snapshot,
            ),
            self.cfg,
        )
        self.assertFalse(outside.allow)
        user_scope = validate_submit(
            operator,
            self.base(
                argv=[r"D:\Python\python.exe", "-m", "pip", "install", "--user", "six"],
                **snapshot,
            ),
            self.cfg,
        )
        self.assertFalse(user_scope.allow)

    def test_gpu_class_promoted(self):
        d = validate_submit(self.user, self.base(resources={"cpu_slots": 2, "mem_mb": 2048, "gpu": 1}), self.cfg)
        self.assertTrue(d.allow)
        self.assertEqual(d.normalized["class"], "gpu")


if __name__ == "__main__":
    unittest.main()

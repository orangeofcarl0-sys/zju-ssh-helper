import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from labd.config import Config
from labd.policy import validate_submit


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        self.user = {"uid": 1002, "name": "<LAB_USER>", "role": "user"}

    def base(self, **over):
        params = {
            "kind": "python",
            "argv": [r"D:\ProgramData\anaconda3\python.exe", r"D:\lab-data\<LAB_USER>\a.py"],
            "cwd": r"D:\lab-data\<LAB_USER>",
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
            self.base(cwd=r"D:\lab-data\LZY", argv=[r"D:\ProgramData\anaconda3\python.exe", r"D:\lab-data\LZY\a.py"]),
            self.cfg,
        )
        self.assertTrue(d.allow)
        self.assertEqual(d.decision, "warn")

    def test_bad_matlab_exe(self):
        d = validate_submit(self.user, self.base(kind="matlab", argv=[r"C:\evil\matlab.exe"]), self.cfg)
        self.assertFalse(d.allow)

    def test_gpu_class_promoted(self):
        d = validate_submit(self.user, self.base(resources={"cpu_slots": 2, "mem_mb": 2048, "gpu": 1}), self.cfg)
        self.assertTrue(d.allow)
        self.assertEqual(d.normalized["class"], "gpu")


if __name__ == "__main__":
    unittest.main()

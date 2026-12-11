"""Tests for the inbox submit CLI (no host process required)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from labops.submit import SubmitError, normalize, write_request  # noqa: E402


class SubmitTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.inbox = Path(self.temp.name) / "inbox"

    def tearDown(self):
        self.temp.cleanup()

    def test_derives_stable_request_id(self):
        data = {"command": "dir", "cwd": "D:\\lab-data\\lzy", "user": "lzy"}
        first = normalize(data)
        second = normalize(dict(data))
        self.assertTrue(first["id"].startswith("req-"))
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(first["id"]), 4 + 32)

    def test_explicit_id_is_kept(self):
        request = normalize({"id": "req-explicit", "command": "dir"})
        self.assertEqual(request["id"], "req-explicit")

    def test_writes_atomically_and_is_idempotent(self):
        data = {"command": "dir", "cwd": "D:\\lab-data\\lzy", "user": "lzy"}
        first = write_request(self.inbox, data)
        second = write_request(self.inbox, data)
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        files = list(self.inbox.glob("*.json"))
        self.assertEqual(len(files), 1)
        stored = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(stored["command"], "dir")
        self.assertEqual(stored["source"], "labops-submit")

    def test_rejects_conflicting_body_for_same_id(self):
        write_request(self.inbox, {"id": "req-same", "command": "dir"})
        with self.assertRaises(SubmitError):
            write_request(self.inbox, {"id": "req-same", "command": "whoami"})

    def test_rejects_empty_command(self):
        with self.assertRaises(ValueError):
            normalize({"command": "  "})

    def test_rejects_non_string_argv(self):
        with self.assertRaises(ValueError):
            normalize({"command": "dir", "argv": ["ok", 1]})


if __name__ == "__main__":
    unittest.main()

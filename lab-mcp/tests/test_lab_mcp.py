import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "lab_mcp.py"
ENV_KEYS = ("LAB_HOST", "LAB_USER", "LAB_KEY")


def load_module():
    spec = importlib.util.spec_from_file_location("lab_mcp_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LabMcpTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_initialize(self):
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        info = response["result"]["serverInfo"]
        self.assertEqual(info["name"], "lab-mcp")
        self.assertEqual(info["version"], self.mod.SERVER_INFO["version"])

    def test_tools_list(self):
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = [tool["name"] for tool in response["result"]["tools"]]
        self.assertEqual(
            names,
            ["lab_workstation", "lab_plan", "lab_job", "lab_usage"],
        )

    def test_version_cli(self):
        result = subprocess.run(
            [sys.executable, str(MODULE_PATH), "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["version"], self.mod.SERVER_INFO["version"])

    def test_missing_env(self):
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        self.assertEqual(sorted(self.mod.missing_env()), ["LAB_HOST", "LAB_KEY", "LAB_USER"])

        os.environ["LAB_HOST"] = "example.invalid"
        os.environ["LAB_USER"] = "tester"
        os.environ["LAB_KEY"] = "/tmp/id_test"
        self.assertEqual(self.mod.missing_env(), [])


if __name__ == "__main__":
    unittest.main()

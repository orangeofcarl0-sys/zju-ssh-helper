import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

MODULE_PATH = Path(__file__).resolve().parents[1] / "lab_mcp.py"
ENV_KEYS = ("LAB_HOST", "LAB_USER", "LAB_KEY")
WORKSPACE_KEY = "LAB_WORKSPACE"


def load_module():
    spec = importlib.util.spec_from_file_location("lab_mcp_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tool_payload(result):
    return json.loads(result["content"][0]["text"])


class LabMcpTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        self._saved_ws = os.environ.get(WORKSPACE_KEY)
        os.environ.pop(WORKSPACE_KEY, None)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if self._saved_ws is None:
            os.environ.pop(WORKSPACE_KEY, None)
        else:
            os.environ[WORKSPACE_KEY] = self._saved_ws

    def test_initialize(self):
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        info = response["result"]["serverInfo"]
        self.assertEqual(info["name"], "lab-mcp")
        self.assertEqual(info["version"], self.mod.SERVER_INFO["version"])
        self.assertIn("未配置 LAB_WORKSPACE", response["result"]["instructions"])

    def test_initialize_with_workspace(self):
        os.environ[WORKSPACE_KEY] = r"D:\lab-data\lzy"
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        instructions = response["result"]["instructions"]
        self.assertIn(r"D:\lab-data\lzy", instructions)
        self.assertIn("新项目", instructions)

    def test_tools_list(self):
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = {tool["name"]: tool for tool in response["result"]["tools"]}
        self.assertEqual(
            list(tools),
            ["lab_workstation", "lab_plan", "lab_job", "lab_usage"],
        )

        plan_kind = tools["lab_plan"]["inputSchema"]["properties"]["kind"]["enum"]
        self.assertNotIn("container", plan_kind)

        job = tools["lab_job"]["inputSchema"]["properties"]["job"]
        self.assertEqual(job["required"], ["kind", "argv"])
        self.assertIn("cwd", job["properties"])
        self.assertIn("project_id", job["properties"])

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

    def test_infer_project_id(self):
        ws = r"D:\lab-data\lzy"
        self.assertEqual(self.mod.infer_project_id(ws, ws), "")
        self.assertEqual(self.mod.infer_project_id(r"D:\lab-data\LZY\lstm", ws), "lstm")
        self.assertEqual(self.mod.infer_project_id(r"D:\lab-data\LZY\lstm\sub", ws), "lstm")
        self.assertEqual(self.mod.infer_project_id(r"E:\shared\data", ws), "data")

    def test_submit_injects_workspace(self):
        os.environ[WORKSPACE_KEY] = r"D:\lab-data\lzy"
        with mock.patch.object(
            self.mod,
            "remote_call",
            return_value={"job_id": "j1", "state": "queued"},
        ) as call:
            result = self.mod.call_tool("lab_job", {
                "action": "submit",
                "job": {"kind": "python", "argv": ["python", "-c", "print(1)"]},
            })

        method, job = call.call_args.args
        self.assertEqual(method, "submit")
        self.assertEqual(job["cwd"], r"D:\lab-data\lzy")
        self.assertNotIn("project_id", job)
        payload = tool_payload(result)
        self.assertEqual(payload["cwd"], r"D:\lab-data\lzy")

    def test_submit_derives_project_id(self):
        os.environ[WORKSPACE_KEY] = r"D:\lab-data\lzy"
        with mock.patch.object(
            self.mod,
            "remote_call",
            return_value={"job_id": "j1", "state": "queued"},
        ) as call:
            result = self.mod.call_tool("lab_job", {
                "action": "submit",
                "job": {
                    "kind": "python",
                    "argv": ["python", "-c", "print(1)"],
                    "cwd": r"D:\lab-data\LZY\lstm\sub",
                },
            })

        _, job = call.call_args.args
        self.assertEqual(job["cwd"], r"D:\lab-data\LZY\lstm\sub")
        self.assertEqual(job["project_id"], "lstm")
        self.assertEqual(tool_payload(result)["project_id"], "lstm")

    def test_submit_preserves_explicit_values(self):
        os.environ[WORKSPACE_KEY] = r"D:\lab-data\lzy"
        with mock.patch.object(
            self.mod,
            "remote_call",
            return_value={"job_id": "j1", "state": "queued"},
        ) as call:
            self.mod.call_tool("lab_job", {
                "action": "submit",
                "job": {
                    "kind": "python",
                    "argv": ["python", "-c", "print(1)"],
                    "cwd": r"D:\lab-data\Public\shared",
                    "project_id": "my-project",
                },
            })

        _, job = call.call_args.args
        self.assertEqual(job["cwd"], r"D:\lab-data\Public\shared")
        self.assertEqual(job["project_id"], "my-project")

    def test_submit_without_workspace_errors(self):
        with mock.patch.object(self.mod, "remote_call") as call:
            result = self.mod.call_tool("lab_job", {
                "action": "submit",
                "job": {"kind": "python", "argv": ["python", "-c", "print(1)"]},
            })

        call.assert_not_called()
        self.assertTrue(result["isError"])
        self.assertIn("LAB_WORKSPACE", tool_payload(result)["error"])

    def test_submit_rejects_non_dict_job(self):
        with mock.patch.object(self.mod, "remote_call") as call:
            result = self.mod.call_tool("lab_job", {"action": "submit", "job": ["bad"]})

        call.assert_not_called()
        self.assertTrue(result["isError"])
        self.assertIn("job 必须是对象", tool_payload(result)["error"])

    def test_lab_plan_reports_workspace(self):
        os.environ[WORKSPACE_KEY] = r"D:\lab-data\lzy"
        with mock.patch.object(
            self.mod,
            "remote_call",
            return_value={"queue": {"queued": 0, "ahead_est_sec": 0}, "eta_p50_sec": 0},
        ), mock.patch.object(self.mod, "local_probe", return_value={"system": "Test"}):
            result = self.mod.call_tool("lab_plan", {"class": "cpu"})

        payload = tool_payload(result)
        self.assertEqual(payload["workspace"], r"D:\lab-data\lzy")
        self.assertEqual(payload["suggested_cwd"], r"D:\lab-data\lzy")


if __name__ == "__main__":
    unittest.main()

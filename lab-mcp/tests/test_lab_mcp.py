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
OPTIONAL_KEYS = ("LAB_WORKSPACE", "LAB_ALLOW_SSH", "LAB_DISABLE_SSH", "LAB_PYTHON", "LAB_XFER_MB")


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
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS + OPTIONAL_KEYS}
        for key in OPTIONAL_KEYS:
            os.environ.pop(key, None)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def set_workspace(self, path=r"D:\lab-data\lzy"):
        os.environ["LAB_WORKSPACE"] = path

    def test_initialize(self):
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        info = response["result"]["serverInfo"]
        self.assertEqual(info["name"], "lab-mcp")
        self.assertEqual(info["version"], self.mod.SERVER_INFO["version"])
        self.assertIn("未配置 LAB_WORKSPACE", response["result"]["instructions"])

    def test_initialize_with_workspace(self):
        self.set_workspace()
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        instructions = response["result"]["instructions"]
        self.assertIn(r"D:\lab-data\lzy", instructions)
        self.assertIn("新项目", instructions)

    def test_tools_list(self):
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = {tool["name"]: tool for tool in response["result"]["tools"]}
        self.assertEqual(
            list(tools),
            [
                "lab_workstation",
                "lab_plan",
                "lab_job",
                "lab_usage",
                "lab_exec",
                "lab_put",
                "lab_get",
                "lab_ssh",
                "lab_shell",
            ],
        )

        plan_kind = tools["lab_plan"]["inputSchema"]["properties"]["kind"]["enum"]
        self.assertNotIn("container", plan_kind)

        job = tools["lab_job"]["inputSchema"]["properties"]["job"]
        self.assertEqual(job["required"], ["kind", "argv"])
        self.assertIn("cwd", job["properties"])
        self.assertIn("project_id", job["properties"])

        exec_props = tools["lab_exec"]["inputSchema"]["properties"]
        self.assertIn("code", exec_props)
        self.assertIn("argv", exec_props)
        self.assertIn("lab_ssh", tools)
        self.assertIn("lab_shell", tools)
        self.assertIn("session", tools["lab_shell"]["inputSchema"]["properties"])

    def test_tools_list_can_disable_direct(self):
        os.environ["LAB_DISABLE_SSH"] = "1"
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = [tool["name"] for tool in response["result"]["tools"]]
        self.assertEqual(len(tools), 7)
        self.assertNotIn("lab_ssh", tools)
        self.assertNotIn("lab_shell", tools)

    def test_python_base_from_status(self):
        with mock.patch.object(
            self.mod, "remote_call", return_value={"python_base": r"D:\Python\python.exe"}
        ) as call:
            first = self.mod.python_base()
            second = self.mod.python_base()
        self.assertEqual(first, r"D:\Python\python.exe")
        self.assertEqual(second, first)
        call.assert_called_once_with("status", {})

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
        self.set_workspace()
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
        self.set_workspace()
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
        self.set_workspace()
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
        self.set_workspace()
        with mock.patch.object(
            self.mod,
            "remote_call",
            return_value={"queue": {"queued": 0, "ahead_est_sec": 0}, "eta_p50_sec": 0},
        ), mock.patch.object(self.mod, "local_probe", return_value={"system": "Test"}):
            result = self.mod.call_tool("lab_plan", {"class": "cpu"})

        payload = tool_payload(result)
        self.assertEqual(payload["workspace"], r"D:\lab-data\lzy")
        self.assertEqual(payload["suggested_cwd"], r"D:\lab-data\lzy")

    # ---------- lab_exec ----------
    def _fake_exec_rpc(self, calls, wait_result=None):
        def fake(method, params, timeout=60):
            calls.append((method, params))
            if method == "submit":
                return {"job_id": "j1", "state": "queued"}
            if method == "job.wait":
                return wait_result or {
                    "job": {"job_id": "j1", "state": "done", "exit_code": 0}
                }
            if method == "job.logs":
                return {"lines": ["hello", "world"], "truncated": False}
            raise AssertionError(f"unexpected method {method}")

        return fake

    def test_lab_exec_code(self):
        self.set_workspace()
        os.environ["LAB_PYTHON"] = r"D:\Python\python.exe"
        calls = []
        with mock.patch.object(self.mod, "remote_call", side_effect=self._fake_exec_rpc(calls)):
            result = self.mod.call_tool("lab_exec", {"code": "print('hi')"})

        payload = tool_payload(result)
        self.assertFalse(result["isError"], payload)
        self.assertEqual(payload["state"], "done")
        self.assertEqual(payload["exit_code"], 0)
        self.assertEqual(payload["output"], "hello\nworld")
        self.assertEqual(payload["cwd"], r"D:\lab-data\lzy")
        submit = calls[0][1]
        self.assertEqual(submit["argv"], [r"D:\Python\python.exe", "-c", "print('hi')"])
        self.assertEqual(submit["kind"], "python")
        self.assertEqual(submit["class"], "interactive")
        self.assertEqual(submit["timeout_sec"], 60)
        self.assertEqual(submit["resources"], {"cpu_slots": 1, "mem_mb": 1024, "gpu": 0})
        self.assertEqual(submit["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(calls[1][1], {"job_id": "j1", "timeout": 65})

    def test_lab_exec_argv_and_default_cwd(self):
        self.set_workspace()
        calls = []
        with mock.patch.object(self.mod, "remote_call", side_effect=self._fake_exec_rpc(calls)):
            result = self.mod.call_tool(
                "lab_exec", {"argv": [r"D:\Python\python.exe", "-V"], "timeout_sec": 10}
            )

        self.assertFalse(result["isError"])
        submit = calls[0][1]
        self.assertEqual(submit["argv"], [r"D:\Python\python.exe", "-V"])
        self.assertEqual(submit["cwd"], r"D:\lab-data\lzy")
        self.assertNotIn("project_id", submit)

    def test_lab_exec_win_argv(self):
        self.set_workspace()
        os.environ["LAB_PYTHON"] = r"D:\Python\python.exe"
        calls = []
        with mock.patch.object(self.mod, "remote_call", side_effect=self._fake_exec_rpc(calls)):
            result = self.mod.call_tool(
                "lab_exec", {"win_argv": ["cmd.exe", "/c", "ver"]}
            )
        payload = tool_payload(result)
        self.assertFalse(result["isError"], payload)
        self.assertEqual(payload["state"], "done")
        submit = calls[0][1]
        self.assertEqual(submit["argv"][0], r"D:\Python\python.exe")
        self.assertEqual(submit["argv"][1], "-c")
        wrapper = submit["argv"][2]
        self.assertIn("subprocess.run(argv", wrapper)
        self.assertIn("'cmd.exe'", wrapper)
        self.assertIn("'/c'", wrapper)
        self.assertIn("'ver'", wrapper)
        self.assertEqual(submit["cwd"], r"D:\lab-data\lzy")

    def test_lab_exec_rejects_both_and_neither(self):
        with mock.patch.object(self.mod, "remote_call") as call:
            both = self.mod.call_tool(
                "lab_exec", {"code": "print(1)", "argv": ["python", "-V"]}
            )
            win_both = self.mod.call_tool(
                "lab_exec", {"argv": ["python", "-V"], "win_argv": ["cmd.exe", "/c", "ver"]}
            )
            neither = self.mod.call_tool("lab_exec", {})
        call.assert_not_called()
        self.assertIn("只能给一个", tool_payload(both)["error"])
        self.assertIn("只能给一个", tool_payload(win_both)["error"])
        self.assertIn("必须提供", tool_payload(neither)["error"])

    def test_lab_exec_rejects_long_code(self):
        self.set_workspace()
        os.environ["LAB_PYTHON"] = r"D:\Python\python.exe"
        with mock.patch.object(self.mod, "remote_call") as call:
            result = self.mod.call_tool("lab_exec", {"code": "x" * (self.mod.MAX_EXEC_CODE + 1)})
        call.assert_not_called()
        self.assertTrue(result["isError"])
        self.assertIn("lab_put", tool_payload(result)["error"])

    def test_lab_exec_without_workspace_errors(self):
        with mock.patch.object(self.mod, "remote_call") as call:
            result = self.mod.call_tool("lab_exec", {"argv": [r"D:\Python\python.exe", "-V"]})
        call.assert_not_called()
        self.assertTrue(result["isError"])
        self.assertIn("LAB_WORKSPACE", tool_payload(result)["error"])

    def test_lab_exec_keeps_explicit_io_encoding(self):
        self.set_workspace()
        os.environ["LAB_PYTHON"] = r"D:\Python\python.exe"
        calls = []
        with mock.patch.object(self.mod, "remote_call", side_effect=self._fake_exec_rpc(calls)):
            self.mod.call_tool(
                "lab_exec", {"code": "print(1)", "env": {"PYTHONIOENCODING": "gbk"}}
            )
        self.assertEqual(calls[0][1]["env"], {"PYTHONIOENCODING": "gbk"})

    def test_lab_exec_wait_timeout(self):
        self.set_workspace()
        os.environ["LAB_PYTHON"] = r"D:\Python\python.exe"
        calls = []
        waited = {"job": {"job_id": "j1", "state": "running"}, "timeout": True}
        with mock.patch.object(
            self.mod, "remote_call", side_effect=self._fake_exec_rpc(calls, waited)
        ):
            result = self.mod.call_tool("lab_exec", {"code": "print(1)", "timeout_sec": 300})
        payload = tool_payload(result)
        self.assertTrue(payload["timed_out"])
        self.assertEqual(payload["state"], "running")
        self.assertIn("lab_job", payload["hint"])

    # ---------- path helpers ----------
    def test_path_mapping(self):
        self.assertEqual(
            self.mod.to_posix_path(r"D:\lab-data\lzy\proj"),
            "/mnt/d/lab-data/lzy/proj",
        )
        self.assertEqual(self.mod.from_posix_path("/mnt/d/lab-data/lzy"), r"D:\lab-data\lzy")
        with self.assertRaises(self.mod.LabError):
            self.mod.to_posix_path(r"\\server\share\x")
        with self.assertRaises(self.mod.LabError):
            self.mod.from_posix_path("/home/lzy/x")

    def test_resolve_workspace_path(self):
        self.set_workspace()
        self.assertEqual(
            self.mod.resolve_workspace_path("proj/a.py")["win"],
            r"D:\lab-data\lzy\proj\a.py",
        )
        self.assertEqual(
            self.mod.resolve_workspace_path(r"D:\lab-data\LZY\a.py")["posix"],
            "/mnt/d/lab-data/LZY/a.py",
        )
        with self.assertRaises(self.mod.LabError):
            self.mod.resolve_workspace_path(r"D:\lab-data\other\a.py")
        with self.assertRaises(self.mod.LabError):
            self.mod.resolve_workspace_path(r"..\..\other\a.py")
        with self.assertRaises(self.mod.LabError):
            self.mod.resolve_workspace_path("/home/lzy/a.py")

    # ---------- lab_put / lab_get ----------
    def test_lab_put_writes_under_workspace(self):
        self.set_workspace()
        ok = {"exit_code": 0, "stdout": b"", "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=ok) as ssh:
            result = self.mod.call_tool(
                "lab_put",
                {"path": "proj/a.py", "content": "print(1)", "mkdir": True},
            )
        payload = tool_payload(result)
        self.assertFalse(result["isError"], payload)
        self.assertEqual(payload["path"], r"D:\lab-data\lzy\proj\a.py")
        cmd = ssh.call_args.args[0]
        self.assertIn("mkdir -p /mnt/d/lab-data/lzy/proj", cmd)
        self.assertIn("if [ -e /mnt/d/lab-data/lzy/proj/a.py ]", cmd)
        self.assertIn("cat > /mnt/d/lab-data/lzy/proj/a.py", cmd)
        self.assertEqual(ssh.call_args.kwargs["input_bytes"], b"print(1)")

    def test_lab_put_refuses_existing(self):
        self.set_workspace()
        exists = {"exit_code": 17, "stdout": b"", "stderr": b"FILE_EXISTS", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=exists):
            result = self.mod.call_tool("lab_put", {"path": "a.py", "content": "x"})
        self.assertTrue(result["isError"])
        self.assertIn("overwrite", tool_payload(result)["error"])

    def test_lab_put_rejects_outside_workspace(self):
        self.set_workspace()
        with mock.patch.object(self.mod, "ssh_exec") as ssh:
            result = self.mod.call_tool(
                "lab_put", {"path": r"D:\lab-data\other\a.py", "content": "x"}
            )
        ssh.assert_not_called()
        self.assertTrue(result["isError"])
        self.assertIn("不在个人工作区", tool_payload(result)["error"])

    def test_lab_put_respects_xfer_limit(self):
        self.set_workspace()
        os.environ["LAB_XFER_MB"] = "1"
        with mock.patch.object(self.mod, "ssh_exec") as ssh:
            result = self.mod.call_tool(
                "lab_put", {"path": "big.bin", "content": "A" * (1024 * 1024 + 1)}
            )
        ssh.assert_not_called()
        self.assertTrue(result["isError"])
        self.assertIn("超过", tool_payload(result)["error"])

    def test_lab_put_base64(self):
        self.set_workspace()
        ok = {"exit_code": 0, "stdout": b"", "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=ok) as ssh:
            result = self.mod.call_tool(
                "lab_put", {"path": "a.bin", "content": "AP8=", "encoding": "base64"}
            )
        self.assertFalse(result["isError"])
        self.assertEqual(ssh.call_args.kwargs["input_bytes"], b"\x00\xff")

    def test_lab_get_text_and_binary(self):
        self.set_workspace()
        text_res = {"exit_code": 0, "stdout": b"hello\n", "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=text_res):
            text = tool_payload(self.mod.call_tool("lab_get", {"path": "a.txt"}))
        self.assertEqual(text["encoding"], "utf-8")
        self.assertEqual(text["text"], "hello\n")

        bin_res = {"exit_code": 0, "stdout": b"\x00\xff", "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=bin_res):
            binary = tool_payload(self.mod.call_tool("lab_get", {"path": "a.bin"}))
        self.assertEqual(binary["encoding"], "base64")
        self.assertEqual(binary["data"], "AP8=")

    def test_lab_get_truncates(self):
        self.set_workspace()
        res = {"exit_code": 0, "stdout": b"abcdef", "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=res) as ssh:
            payload = tool_payload(
                self.mod.call_tool("lab_get", {"path": "a.txt", "max_bytes": 4})
            )
        self.assertTrue(payload["truncated"])
        self.assertEqual(payload["text"], "abcd")
        self.assertIn("head -c 5 /mnt/d/lab-data/lzy/a.txt", ssh.call_args.args[0])

    # ---------- lab_ssh ----------
    def test_lab_ssh_can_be_disabled(self):
        os.environ["LAB_DISABLE_SSH"] = "1"
        with mock.patch.object(self.mod, "ssh_exec") as ssh:
            result = self.mod.call_tool("lab_ssh", {"command": "pwd"})
        ssh.assert_not_called()
        self.assertTrue(result["isError"])
        self.assertIn("lab_ssh", tool_payload(result)["error"])

    def test_lab_ssh_runs_in_workspace(self):
        self.set_workspace()
        ok = {"exit_code": 0, "stdout": b"/mnt/d/lab-data/lzy\n", "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=ok) as ssh:
            result = self.mod.call_tool("lab_ssh", {"command": "pwd"})
        payload = tool_payload(result)
        self.assertFalse(result["isError"], payload)
        self.assertEqual(payload["cwd"], "/mnt/d/lab-data/lzy")
        self.assertEqual(ssh.call_args.args[0], "cd /mnt/d/lab-data/lzy && pwd")

    def test_initialize_mentions_direct_channels(self):
        response = self.mod.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        instructions = response["result"]["instructions"]
        self.assertIn("lab_ssh / lab_shell 默认启用", instructions)
        self.assertIn("lab_shell", instructions)
        self.assertIn("GUI/COM", instructions)
        self.assertIn("session 0", instructions)

    # ---------- lab_shell ----------
    def test_lab_shell_open(self):
        self.set_workspace()
        ok = {"exit_code": 0, "stdout": b"/mnt/d/lab-data/lzy\n", "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=ok) as ssh:
            result = self.mod.call_tool(
                "lab_shell", {"action": "open", "session": "train", "command": "python3 -q"}
            )
        payload = tool_payload(result)
        self.assertFalse(result["isError"], payload)
        self.assertEqual(payload["session"], "lab-train")
        cmd = ssh.call_args.args[0]
        self.assertIn("tmux new-session -d -s lab-train", cmd)
        self.assertIn("-c /mnt/d/lab-data/lzy", cmd)
        self.assertIn("bash -lc 'python3 -q'", cmd)
        self.assertIn("remain-on-exit on", cmd)

    def test_lab_shell_send_and_read(self):
        self.set_workspace()
        ok = {"exit_code": 0, "stdout": b"", "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=ok) as ssh:
            send = self.mod.call_tool(
                "lab_shell", {"action": "send", "session": "main", "text": "echo 中文"}
            )
        self.assertFalse(send["isError"])
        cmd = ssh.call_args.args[0]
        self.assertIn("tmux send-keys -t lab-main -l -- 'echo 中文'", cmd)
        self.assertIn("tmux send-keys -t lab-main Enter", cmd)

        read_ok = {"exit_code": 0, "stdout": "中文输出\n".encode(), "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=read_ok) as ssh:
            read = self.mod.call_tool(
                "lab_shell", {"action": "read", "session": "main", "lines": 20}
            )
        payload = tool_payload(read)
        self.assertEqual(payload["text"], "中文输出")
        self.assertIn("capture-pane -p -J -t lab-main -S -20", ssh.call_args.args[0])

    def test_lab_shell_list_filters_prefix(self):
        out = b"lab-main 1700000000 0 bash\nuser-shell 1700000001 0 zsh\n"
        ok = {"exit_code": 0, "stdout": out, "stderr": b"", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=ok):
            result = self.mod.call_tool("lab_shell", {"action": "list"})
        payload = tool_payload(result)
        self.assertEqual([s["session"] for s in payload["sessions"]], ["lab-main"])
        self.assertEqual(payload["sessions"][0]["command"], "bash")

    def test_lab_shell_rejects_bad_session_name(self):
        with mock.patch.object(self.mod, "ssh_exec") as ssh:
            result = self.mod.call_tool("lab_shell", {"action": "open", "session": "a; rm -rf /"})
        ssh.assert_not_called()
        self.assertTrue(result["isError"])
        self.assertIn("session", tool_payload(result)["error"])

    def test_lab_shell_close_missing_is_idempotent(self):
        missing = {"exit_code": 20, "stdout": b"", "stderr": b"NO_SESSION", "timed_out": False}
        with mock.patch.object(self.mod, "ssh_exec", return_value=missing):
            result = self.mod.call_tool("lab_shell", {"action": "close", "session": "gone"})
        self.assertFalse(tool_payload(result)["closed"])


if __name__ == "__main__":
    unittest.main()

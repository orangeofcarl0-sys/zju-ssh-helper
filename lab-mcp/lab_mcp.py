#!/usr/bin/env python3
"""Minimal stdio MCP server for labd (Python stdlib, no npm deps).

Transport to the workstation is one-shot `ssh ... labd-client --call ...`
per tool call.  This deliberately avoids streaming stdin over Windows
OpenSSH, which does not forward redirected stdin until EOF (observed with
OpenSSH_for_Windows_9.5p2).

Tools: lab_workstation, lab_plan, lab_job, lab_usage.

Identity is supplied by the environment, never hard-coded:
  LAB_HOST (required), LAB_USER (required), LAB_KEY (required),
  LAB_PORT (default 2222), LAB_REMOTE_CLIENT (default /opt/lab/bin/labd-client),
  LAB_WORKSPACE (optional: remote Windows workspace used as the default job cwd).
"""
from __future__ import annotations

import json
import ntpath
import os
import platform
import shlex
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "lab-mcp", "version": "0.3.0"}

# Connection identity is deliberately NOT baked in: this file is a public,
# generic tool.  The installer (or your MCP client config) supplies these.
# LAB_PORT / LAB_REMOTE_CLIENT are public conventions and may use defaults.
HOST = os.environ.get("LAB_HOST", "")
PORT = os.environ.get("LAB_PORT", "2222")
USER = os.environ.get("LAB_USER", "")
KEY = os.environ.get("LAB_KEY", "")
REMOTE_CLIENT = os.environ.get("LAB_REMOTE_CLIENT", "/opt/lab/bin/labd-client")
if platform.system() == "Windows":
    _win_ssh = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "OpenSSH", "ssh.exe")
else:
    _win_ssh = ""
SSH = os.environ.get("LAB_SSH", _win_ssh if _win_ssh and os.path.exists(_win_ssh) else "ssh")
DEBUG_LOG = os.environ.get("LAB_MCP_DEBUG", "").strip()

REQUIRED_ENV = ("LAB_HOST", "LAB_USER", "LAB_KEY")


def missing_env() -> List[str]:
    """Return required variables that are absent or empty.

    Read dynamically so the installer/tests can set or clear them without
    re-importing this module.
    """
    return [name for name in REQUIRED_ENV if not os.environ.get(name)]


def workspace() -> str:
    """Return the configured remote workspace (a Windows path), or "".

    `LAB_WORKSPACE` is optional so old installs keep working; it is a path on
    the workstation, never the local MCP process cwd.
    """
    value = os.environ.get("LAB_WORKSPACE", "").strip()
    trimmed = value.rstrip("\\/")
    # Keep a bare drive root such as `D:\` intact; strip only longer paths.
    return trimmed if len(trimmed) >= 2 else value


def build_instructions() -> str:
    """Server-level guidance sent once in the MCP initialize result."""
    ws = workspace()
    if ws:
        return (
            "工作站 MCP 使用说明：\n"
            "- 提交前先用 lab_workstation 看队列/执行器，用 lab_plan 判断本机还是远端。\n"
            f"- 你的个人工作区是 {ws}（工作站上的 Windows 路径）。\n"
            f"- lab_job submit 省略 cwd 时默认使用该工作区；新项目请用 {ws}\\<project> 作为 cwd。\n"
            "- project_id 省略时按 cwd 推断：工作区下第一段目录名；cwd 就是工作区根时不生成。\n"
            "- 共享数据放管理员指定的 Public 目录；不要写入其他成员目录。\n"
            "- argv、cwd、env 都会进入审计；不要放私钥、密码或 token。"
        )
    return (
        "工作站 MCP 使用说明：\n"
        "- 未配置 LAB_WORKSPACE；lab_job submit 必须显式提供 cwd，"
        "且是工作站上的 Windows 绝对路径。\n"
        "- 提交前先用 lab_workstation 看状态，用 lab_plan 判断本机还是远端。\n"
        "- argv、cwd、env 都会进入审计；不要放私钥、密码或 token。"
    )


def debug_frame(direction: str, payload: Any) -> None:
    """Opt-in JSON-RPC frame log for client compatibility debugging.

    Only frames are written; no secrets are added.  Keep this disabled in
    normal use because job specs may contain paths.
    """
    if not DEBUG_LOG:
        return
    try:
        with open(DEBUG_LOG, "a", encoding="utf-8") as f:
            f.write(f"{direction} {payload!r}\n")
    except OSError:
        pass


class LabError(Exception):
    pass


def remote_call(method: str, params: Dict[str, Any], timeout: float = 60.0) -> Any:
    payload = json.dumps(params, ensure_ascii=False, separators=(",", ":"))
    # ssh joins its argv with spaces and the remote shell re-parses the
    # command, so the whole remote command must be ONE argument with the
    # JSON shell-quoted.
    remote_cmd = " ".join(shlex.quote(x) for x in (REMOTE_CLIENT, "--call", method, payload))
    cmd = [
        SSH, "-T", "-p", PORT, "-i", KEY,
        "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=10",
        f"{USER}@{HOST}",
        remote_cmd,
    ]
    env = os.environ.copy()
    # Git-for-Windows' MSYS ssh rewrites POSIX paths in argv (e.g.
    # /opt/lab/bin/labd-client -> C:/Program Files/Git/opt/...).  Disable it
    # so the remote command is passed verbatim.
    env.setdefault("MSYS2_ARG_CONV_EXCL", "*")
    try:
        # 远端 labd-client 用 ensure_ascii=False 输出中文（策略拒绝理由等）。不指定编码时
        # Windows 会按 ANSI 代码页（cp936）解，模型看到的第一条拒绝理由就是乱码。
        out = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LabError(f"ssh/labd 调用失败：{exc}") from exc
    if out.returncode != 0:
        msg = (out.stderr or out.stdout or "").strip()
        raise LabError(f"labd 调用失败（{method}）：{msg[:500]}")
    try:
        return json.loads(out.stdout)
    except json.JSONDecodeError as exc:
        raise LabError(f"labd 返回非 JSON：{out.stdout[:300]}") from exc


def _run(cmd: List[str], timeout: float = 5.0) -> Optional[str]:
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout
        )
        if out.returncode == 0:
            return out.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def local_probe() -> Dict[str, Any]:
    system = platform.system()
    probe: Dict[str, Any] = {"system": system}
    try:
        usage = shutil.disk_usage(os.getcwd())
        probe["disk_free_gb"] = round(usage.free / 1e9, 1)
    except OSError:
        pass

    if system == "Windows":
        cpu = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-Counter '\\Processor(_Total)\\% Processor Time').CounterSamples[0].CookedValue"])
        mem = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-Counter '\\Memory\\Available MBytes').CounterSamples[0].CookedValue"])
        if cpu:
            try:
                probe["cpu_load_pct"] = round(float(cpu.replace(",", ".")), 1)
            except ValueError:
                pass
        if mem:
            try:
                probe["mem_avail_gb"] = round(float(mem.replace(",", ".")) / 1024.0, 1)
            except ValueError:
                pass
    else:
        try:
            with open("/proc/loadavg", encoding="utf-8") as f:
                probe["load1"] = float(f.read().split()[0])
        except (OSError, ValueError):
            pass
        try:
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        probe["mem_avail_gb"] = round(int(line.split()[1]) / 1024 / 1024, 1)
                        break
        except (OSError, ValueError):
            pass

    gpu = _run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                "--format=csv,noheader"])
    if gpu:
        probe["gpu"] = gpu
    return probe


def decide_placement(args: Dict[str, Any], local: Dict[str, Any], remote: Dict[str, Any]) -> Dict[str, Any]:
    reasons: List[str] = []
    mode = str(args.get("project_mode", "local"))
    if mode == "remote":
        return {"placement": "remote", "reasons": ["project mode=remote"]}

    requires_gpu = bool(args.get("requires_gpu", False))
    if requires_gpu and not local.get("gpu"):
        reasons.append("requires_gpu and no local GPU")
        return {"placement": "remote", "reasons": reasons}

    est_mem = float(args.get("est_mem_gb", 0) or 0)
    avail = local.get("mem_avail_gb")
    if est_mem and avail is not None and avail < est_mem * 1.4:
        reasons.append(f"local mem {avail}G < est {est_mem}G x1.4")
        return {"placement": "remote", "reasons": reasons}

    load = local.get("cpu_load_pct")
    if load is not None and load > 70:
        reasons.append(f"local CPU load {load}% > 70%")
        return {"placement": "remote", "reasons": reasons}

    if args.get("force_remote"):
        return {"placement": "remote", "reasons": ["force_remote"]}
    return {"placement": "local", "reasons": reasons or ["local resources available"]}


def infer_project_id(cwd: str, ws: str) -> str:
    """Infer a project id from a Windows job cwd.

    Prefer the first directory under the personal workspace; fall back to the
    cwd basename when the job points outside it.  A cwd equal to the workspace
    root has no project id.
    """
    if not cwd:
        return ""
    cwd_norm = ntpath.normpath(cwd)
    if ws:
        ws_norm = ntpath.normpath(ws)
        if ntpath.normcase(cwd_norm) == ntpath.normcase(ws_norm):
            return ""
        prefix = ntpath.normcase(ws_norm) + "\\"
        if ntpath.normcase(cwd_norm).startswith(prefix):
            rel = cwd_norm[len(ws_norm) + 1:]
            return rel.split("\\", 1)[0] if rel else ""
    return ntpath.basename(cwd_norm)


JOB_SCHEMA = {
    "type": "object",
    "description": (
        "submit 时的 labd job 参数。cwd 是工作站上的 Windows 绝对路径；"
        "省略时用 LAB_WORKSPACE。新项目使用 <LAB_WORKSPACE>\\<project>，"
        "project_id 省略时按 cwd 推断。"
    ),
    "properties": {
        "kind": {
            "type": "string",
            "enum": ["python", "matlab", "shell"],
            "description": "成员用 python；matlab/shell 仅管理员可用。",
        },
        "argv": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 64,
            "description": "命令与参数；argv[0] 必须是允许的解释器。",
        },
        "cwd": {
            "type": "string",
            "description": "工作站 Windows 绝对路径；省略时用 LAB_WORKSPACE。",
        },
        "project_id": {
            "type": "string",
            "description": "项目名；省略时按 cwd 推断，工作区下第一段目录名。",
        },
        "class": {"type": "string", "enum": ["interactive", "cpu", "gpu", "batch", "io"]},
        "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 259200},
        "est_sec": {"type": "integer", "minimum": 0},
        "resources": {
            "type": "object",
            "properties": {
                "cpu_slots": {"type": "integer", "minimum": 1, "maximum": 64},
                "mem_mb": {"type": "integer", "minimum": 1},
                "gpu": {"type": "integer", "minimum": 0, "maximum": 1},
            },
        },
        "env": {"type": "object", "additionalProperties": {"type": "string"}},
        "priority": {"type": "integer", "minimum": 0, "maximum": 100},
        "idempotency_key": {"type": "string"},
    },
    "required": ["kind", "argv"],
}


TOOLS = [
    {
        "name": "lab_workstation",
        "description": "查看工作站队列、执行器、GPU 与磁盘状态。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "lab_plan",
        "description": "评估任务应在本机还是工作站执行，返回 placement、理由与个人工作区。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["python", "matlab"]},
                "class": {"type": "string", "enum": ["interactive", "cpu", "gpu", "batch", "io"]},
                "est_sec": {"type": "integer"},
                "est_mem_gb": {"type": "number"},
                "requires_gpu": {"type": "boolean"},
                "project_mode": {"type": "string", "enum": ["local", "hybrid", "remote"]},
                "force_remote": {"type": "boolean"},
            },
        },
    },
    {
        "name": "lab_job",
        "description": (
            "提交/查询/取消 labd 作业。submit 时 job.cwd 是工作站上的 Windows 绝对路径；"
            "省略时用 LAB_WORKSPACE。新项目用 <LAB_WORKSPACE>\\<project>，"
            "project_id 省略时按 cwd 推断。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["submit", "list", "get", "logs", "cancel"]},
                "job": JOB_SCHEMA,
                "job_id": {"type": "string"},
                "state": {"type": "string"},
                "limit": {"type": "integer"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "lab_usage",
        "description": "查看成员/项目用量与磁盘余量。",
        "inputSchema": {
            "type": "object",
            "properties": {"scan": {"type": "boolean"}},
            "additionalProperties": False,
        },
    },
]


def tool_result(payload: Any, is_error: bool = False) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        "isError": is_error,
    }


def call_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    try:
        if name == "lab_workstation":
            return tool_result(remote_call("status", {}))
        if name == "lab_plan":
            remote = remote_call("assess", {
                "class": args.get("class", "cpu"),
                "est_sec": args.get("est_sec", 1800),
            })
            local = local_probe()
            decision = decide_placement(args, local, remote)
            ws = workspace()
            return tool_result({
                "decision": decision,
                "workspace": ws or None,
                "suggested_cwd": ws or None,
                "local": local,
                "remote": remote,
            })
        if name == "lab_job":
            action = args.get("action")
            if action == "submit":
                raw_job = args.get("job")
                if raw_job is None:
                    raw_job = {}
                if not isinstance(raw_job, dict):
                    raise LabError("job 必须是对象")
                job = dict(raw_job)

                cwd_value = job.get("cwd")
                if cwd_value is not None and not isinstance(cwd_value, str):
                    raise LabError("job.cwd 必须是字符串")
                cwd = (cwd_value or "").strip()
                ws = workspace()
                if not cwd:
                    if not ws:
                        raise LabError("job.cwd 缺失，且未配置 LAB_WORKSPACE")
                    job["cwd"] = ws
                    cwd = ws

                project_id = job.get("project_id")
                if project_id is not None and not isinstance(project_id, str):
                    raise LabError("job.project_id 必须是字符串")
                if project_id is None:
                    inferred = infer_project_id(cwd, ws)
                    if inferred:
                        job["project_id"] = inferred

                result = remote_call("submit", job, timeout=120)
                if isinstance(result, dict):
                    result.setdefault("cwd", cwd)
                    if job.get("project_id") is not None:
                        result.setdefault("project_id", job["project_id"])
                return tool_result(result)
            if action == "list":
                return tool_result(remote_call("job.list", {
                    "state": args.get("state"),
                    "limit": int(args.get("limit", 50)),
                }))
            if action == "get":
                return tool_result(remote_call("job.get", {"job_id": args["job_id"]}))
            if action == "logs":
                return tool_result(remote_call("job.logs", {"job_id": args["job_id"], "tail": 200}))
            if action == "cancel":
                return tool_result(remote_call("job.cancel", {"job_id": args["job_id"]}))
            raise LabError(f"未知 action: {action}")
        if name == "lab_usage":
            return tool_result(remote_call("usage", {"scan": bool(args.get("scan", False))}, timeout=180))
        raise LabError(f"未知工具: {name}")
    except LabError as exc:
        return tool_result({"error": str(exc)}, is_error=True)
    except Exception as exc:  # noqa: BLE001
        return tool_result({"error": f"{type(exc).__name__}: {exc}"}, is_error=True)


def handle(req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if "id" not in req:
        return None
    req_id = req["id"]
    method = req.get("method")
    params = req.get("params") or {}
    try:
        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
                "instructions": build_instructions(),
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            result = call_tool(str(name), args)
        else:
            return {"jsonrpc": "2.0", "id": req_id,
                    "error": {"code": -32601, "message": f"unknown method: {method}"}}
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:  # noqa: BLE001
        return {"jsonrpc": "2.0", "id": req_id,
                "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}


def main() -> int:
    # `--version` is for humans and installers; do not touch stdin.
    if "--version" in sys.argv[1:]:
        sys.stdout.write(json.dumps(SERVER_INFO, ensure_ascii=False) + "\n")
        return 0

    missing = missing_env()
    if missing:
        sys.stderr.write(
            "lab-mcp: missing environment variable(s): " + ", ".join(missing) + "\n"
            "Run lab-mcp/install.ps1 (Windows) or lab-mcp/install.sh (macOS/Linux),\n"
            "or set the variables in your MCP client config.\n"
        )
        return 3

    # MCP stdio is UTF-8 by specification.  On Windows, text-mode stdout
    # defaults to the ANSI code page (often GBK); a client such as Codex
    # then fails to decode our Chinese tool descriptions and reports a
    # tools/list timeout.  Use binary streams and encode explicitly.
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    for raw in stdin:
        try:
            line = raw.decode("utf-8", "replace").strip()
        except Exception as exc:  # noqa: BLE001
            debug_frame("ERR", f"decode: {exc}")
            continue
        if not line:
            continue
        debug_frame("IN ", line[:4000])
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            debug_frame("ERR", f"json: {exc}")
            continue
        try:
            resp = handle(req)
        except Exception as exc:  # noqa: BLE001
            debug_frame("ERR", f"{type(exc).__name__}: {exc}")
            continue
        if resp is not None:
            # ASCII escapes keep the frame portable across clients that
            # mishandle UTF-8 on Windows pipes; JSON clients decode them
            # back to the original Chinese text.
            out = json.dumps(resp, ensure_ascii=True)
            debug_frame("OUT", out[:4000])
            stdout.write(out.encode("ascii") + b"\n")
            stdout.flush()
        else:
            debug_frame("OUT", "<none>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Minimal stdio MCP server for labd (Python stdlib, no npm deps).

Transport to the workstation is one-shot `ssh ... labd-client --call ...`
per tool call.  This deliberately avoids streaming stdin over Windows
OpenSSH, which does not forward redirected stdin until EOF (observed with
OpenSSH_for_Windows_9.5p2).

Tools: lab_workstation, lab_plan, lab_job, lab_exec, lab_usage, lab_put,
lab_get, plus lab_ssh/lab_shell unless LAB_DISABLE_SSH is set.

Identity is supplied by the environment, never hard-coded:
  LAB_HOST (required), LAB_USER (required), LAB_KEY (required),
  LAB_PORT (default 2222), LAB_REMOTE_CLIENT (default /opt/lab/bin/labd-client),
  LAB_WORKSPACE (optional: remote Windows workspace used as the default job cwd),
  LAB_PYTHON (optional: base Python for `lab_exec.code`),
  LAB_DISABLE_SSH (optional: "1" disables lab_ssh/lab_shell),
  LAB_XFER_MB (optional: lab_put/lab_get size limit, default 8).
"""
from __future__ import annotations

import base64
import binascii
import json
import ntpath
import os
import platform
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "lab-mcp", "version": "0.6.1"}

MAX_EXEC_CODE = 4000          # labd policy max_arg_len is 4096
MAX_EXEC_OUTPUT = 16000
MAX_SSH_STDOUT = 32000
MAX_SSH_STDERR = 8000
MAX_SHELL_TEXT = 4000
MAX_SHELL_OUTPUT = 16000
MAX_SHELL_LINES = 500
DEFAULT_XFER_MB = 8
MAX_XFER_MB = 64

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


def allow_ssh() -> bool:
    """Direct channels (lab_ssh / lab_shell) are on unless explicitly disabled.

    `LAB_DISABLE_SSH=1` is the supported opt-out.  `LAB_ALLOW_SSH=0` is kept
    for configs written by 0.4.x, where raw ssh was opt-in.
    """
    if os.environ.get("LAB_DISABLE_SSH", "").strip().lower() in ("1", "true", "yes", "on"):
        return False
    value = os.environ.get("LAB_ALLOW_SSH", "").strip().lower()
    return value not in ("0", "false", "no", "off")


def xfer_limit_mb() -> int:
    try:
        value = int(os.environ.get("LAB_XFER_MB", "") or DEFAULT_XFER_MB)
    except ValueError:
        value = DEFAULT_XFER_MB
    return max(1, min(MAX_XFER_MB, value))


_PYTHON_BASE: Optional[str] = None


def python_base() -> str:
    """Resolve the workstation's base Python (Windows path).

    Prefer `LAB_PYTHON`; otherwise ask labd's `status` once and cache it.  The
    path is public configuration, not a secret, and keeping it server-side
    avoids a second copy that can drift from labd.json.
    """
    global _PYTHON_BASE
    env = os.environ.get("LAB_PYTHON", "").strip()
    if env:
        return env
    if _PYTHON_BASE is None:
        status = remote_call("status", {})
        if isinstance(status, dict):
            _PYTHON_BASE = str(status.get("python_base") or "").strip()
    return _PYTHON_BASE or ""


def _ssh_argv(remote_cmd: str) -> List[str]:
    return [
        SSH, "-T", "-p", PORT, "-i", KEY,
        "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=10",
        f"{USER}@{HOST}",
        remote_cmd,
    ]


def _ssh_env() -> Dict[str, str]:
    env = os.environ.copy()
    # Git-for-Windows' MSYS ssh rewrites POSIX paths in argv (e.g.
    # /opt/lab/bin/labd-client -> C:/Program Files/Git/opt/...).  Disable it
    # so the remote command is passed verbatim.
    env.setdefault("MSYS2_ARG_CONV_EXCL", "*")
    return env


def ssh_exec(remote_cmd: str, timeout: float, input_bytes: Optional[bytes] = None) -> Dict[str, Any]:
    """Run one command over ssh and return raw bytes.

    Used by lab_ssh / lab_put / lab_get.  Unlike `remote_call`, this does not
    go through labd: the command runs as the member's Linux account.
    """
    try:
        proc = subprocess.Popen(
            _ssh_argv(remote_cmd),
            stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_ssh_env(),
        )
    except OSError as exc:
        raise LabError(f"ssh 启动失败：{exc}") from exc
    timed_out = False
    try:
        out, err = proc.communicate(input=input_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out, err = b"", b""
    return {"exit_code": proc.returncode, "stdout": out, "stderr": err, "timed_out": timed_out}


def _clip_text(text: str, limit: int) -> Tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return "...[truncated]...\n" + text[-limit:], True


def _windows_abs(path: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:[\\/]", path)) or path.startswith("\\\\")


def _under_win(child: str, root: str) -> bool:
    c = ntpath.normcase(ntpath.normpath(child))
    r = ntpath.normcase(ntpath.normpath(root))
    if c == r:
        return True
    if r.endswith(":\\"):
        return c.startswith(r)
    return c.startswith(r + "\\")


def to_posix_path(win: str) -> str:
    """Map a Windows drive path to WSL's /mnt/<drive>/... view."""
    p = win.strip().replace("\\", "/")
    if p.startswith("//"):
        raise LabError(f"不支持 UNC 路径：{win}")
    m = re.match(r"^([A-Za-z]):(?:/(.*))?$", p)
    if not m:
        raise LabError(f"不是 Windows 绝对路径：{win}")
    rest = (m.group(2) or "").strip("/")
    return "/mnt/" + m.group(1).lower() + ("/" + rest if rest else "")


def from_posix_path(path: str) -> str:
    """Map /mnt/<drive>/... back to a Windows drive path."""
    norm = posixpath.normpath(path.strip())
    m = re.match(r"^/mnt/([A-Za-z])(?:/(.*))?$", norm)
    if not m:
        raise LabError(f"只支持 /mnt/<盘符>/... 形式：{path}")
    rest = (m.group(2) or "").replace("/", "\\")
    drive = m.group(1).upper() + ":\\"
    return drive + rest if rest else drive


def resolve_workspace_path(raw: str) -> Dict[str, str]:
    """Resolve a Windows/relative/WSL path and require it under the workspace."""
    ws = workspace()
    if not ws:
        raise LabError("未配置 LAB_WORKSPACE；lab_put/lab_get 需要个人工作区")
    value = (raw or "").strip()
    if not value:
        raise LabError("path 不能为空")
    if "\x00" in value:
        raise LabError("path 包含 NUL")
    if value.startswith("/"):
        win = from_posix_path(value)
    elif _windows_abs(value):
        win = ntpath.normpath(value)
    else:
        win = ntpath.normpath(ntpath.join(ws, value))
    if not _under_win(win, ws):
        raise LabError(f"路径不在个人工作区内：{win}")
    return {"win": win, "posix": to_posix_path(win)}


def resolve_ssh_cwd(raw: str) -> str:
    """Resolve lab_ssh's cwd to a POSIX path; no workspace containment."""
    value = (raw or "").strip()
    if not value:
        ws = workspace()
        return to_posix_path(ws) if ws else ""
    if value.startswith("/"):
        return posixpath.normpath(value)
    if _windows_abs(value):
        return to_posix_path(value)
    ws = workspace()
    if not ws:
        raise LabError("cwd 是相对路径，但未配置 LAB_WORKSPACE")
    return to_posix_path(ntpath.normpath(ntpath.join(ws, value)))


def build_instructions() -> str:
    """Server-level guidance sent once in the MCP initialize result."""
    ws = workspace()
    lines = ["工作站 MCP 使用说明："]
    if ws:
        lines += [
            f"- 你的个人工作区是 {ws}（工作站上的 Windows 路径）。",
            f"- lab_job/lab_exec 省略 cwd 时默认使用该工作区；新项目请用 {ws}\\<project> 作为 cwd。",
            "- project_id 省略时按 cwd 推断：工作区下第一段目录名；cwd 就是工作区根时不生成。",
        ]
    else:
        lines += [
            "- 未配置 LAB_WORKSPACE；lab_job/lab_exec 必须显式提供 cwd，"
            "且是工作站上的 Windows 绝对路径。",
        ]
    lines += [
        "- 提交前先用 lab_workstation 看队列/执行器，用 lab_plan 判断本机还是远端。",
        "- lab_exec 用于需要立即看结果的短命令（Python 代码或 argv），走 labd 队列/策略/审计；",
        "  超过 60s 的任务用 lab_job。",
        f"- lab_put/lab_get 用于个人工作区内的小文件（默认 ≤{xfer_limit_mb()}MB）；"
        "它们直连 SSH，不经 labd 审计。",
        "  长脚本先 lab_put 成 .py，再用 lab_exec/lab_job 运行。",
        "- Windows GUI/COM 程序（SolidWorks 等）需要交互式桌面，不能用 lab_exec/lab_ssh"
        "（labrunner 在 session 0）；这类任务由交互式 worker（labctl run ps/exe）执行，"
        "或联系管理员。",
        "- 不要为让 labrunner 启动 GUI 程序去改 DCOM 权限；权限不等于桌面。",
        "- argv、cwd、env 都会进入审计；不要放私钥、密码或 token。",
    ]
    if allow_ssh():
        lines += [
            "- lab_ssh / lab_shell 默认启用：直接在成员 Linux 账户执行命令或维护 tmux 会话，"
            "绕过 labd 策略、超时与审计。",
            "  需要审计/排队的长作业仍用 lab_job；几十秒的小命令优先 lab_exec。",
            "- lab_shell 适合交互式/长任务：open → send → read → close；会话以 lab- 开头，"
            "断线后可继续。",
        ]
    else:
        lines.append("- lab_ssh/lab_shell 已禁用（LAB_DISABLE_SSH=1）。")
    return "\n".join(lines)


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
    cmd = _ssh_argv(remote_cmd)
    env = _ssh_env()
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


def fill_defaults(job: Dict[str, Any]) -> Tuple[str, str]:
    """Apply LAB_WORKSPACE as the default cwd and infer project_id in place."""
    cwd_value = job.get("cwd")
    if cwd_value is not None and not isinstance(cwd_value, str):
        raise LabError("cwd 必须是字符串")
    cwd = (cwd_value or "").strip()
    ws = workspace()
    if not cwd:
        if not ws:
            raise LabError("cwd 缺失，且未配置 LAB_WORKSPACE")
        cwd = ws
        job["cwd"] = ws
    project_id = job.get("project_id")
    if project_id is not None and not isinstance(project_id, str):
        raise LabError("project_id 必须是字符串")
    if project_id is None:
        inferred = infer_project_id(cwd, ws)
        if inferred:
            job["project_id"] = inferred
    return cwd, ws


def _int_arg(args: Dict[str, Any], name: str, default: int, minimum: int, maximum: int) -> int:
    raw = args.get(name)
    if raw is None:
        raw = default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise LabError(f"{name} 必须是整数") from None
    if value < minimum or value > maximum:
        raise LabError(f"{name} 超出范围：{minimum}–{maximum}")
    return value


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
    {
        "name": "lab_exec",
        "description": (
            "同步执行一个短作业，返回退出码与输出。走 labd 队列/策略/审计；"
            "code / argv / win_argv 三选一，省略 cwd 时用 LAB_WORKSPACE。"
            "win_argv 用来跑 Windows 命令，以 labrunner 非管理员身份执行（无 GUI/UAC）。"
            "超过 wait_sec 仍未完成会返回 job_id，可继续用 lab_job 查询。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Python 源码（≤4000 字符）；与 argv/win_argv 三选一。",
                },
                "argv": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "description": "完整命令数组；argv[0] 必须是允许的 Python 解释器。",
                },
                "win_argv": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 32,
                    "description": (
                        "Windows 命令数组（如 ['cmd.exe','/c','ipconfig']）；"
                        "以 labrunner 非管理员运行，无 GUI/UAC。"
                    ),
                },
                "cwd": {
                    "type": "string",
                    "description": "工作站 Windows 绝对路径；省略时用 LAB_WORKSPACE。",
                },
                "env": {"type": "object", "additionalProperties": {"type": "string"}},
                "timeout_sec": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 300,
                    "description": "作业超时秒数，默认 60。",
                },
                "wait_sec": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 300,
                    "description": "同步等待上限，默认 timeout_sec+5。",
                },
            },
        },
    },
    {
        "name": "lab_put",
        "description": (
            "把一个小文件写入个人工作区（直连 SSH，不经 labd 审计）。"
            "path 用工作站 Windows 路径或相对工作区的路径；默认不覆盖已有文件。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "目标路径，必须在 LAB_WORKSPACE 下。"},
                "content": {"type": "string", "description": "文件内容（文本或 base64）。"},
                "encoding": {"type": "string", "enum": ["utf-8", "base64"]},
                "overwrite": {"type": "boolean", "description": "为 true 才允许覆盖；默认 false。"},
                "mkdir": {"type": "boolean", "description": "为 true 时自动创建父目录。"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "name": "lab_get",
        "description": (
            "读取个人工作区内的一个小文件（直连 SSH，不经 labd 审计）。"
            "文本按 UTF-8 返回，二进制按 base64 返回。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "源路径，必须在 LAB_WORKSPACE 下。"},
                "encoding": {"type": "string", "enum": ["auto", "utf-8", "base64"]},
                "max_bytes": {"type": "integer", "minimum": 1},
            },
            "required": ["path"],
        },
    },
]

SSH_TOOL = {
    "name": "lab_ssh",
    "description": (
        "在成员 Linux 账户执行一条一次性命令（无 PTY），返回 stdout/stderr/退出码。"
        "这是原生 SSH 通道：绕过 labd 策略、资源记账与审计；默认不注册，"
        "默认开启；LAB_DISABLE_SSH=1 关闭。"
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "要交给远端 shell 的命令。"},
            "cwd": {"type": "string", "description": "工作站 Windows 路径或 WSL 路径；省略时用工作区。"},
            "timeout_sec": {"type": "integer", "minimum": 1, "maximum": 600},
        },
        "required": ["command"],
    },
}


SHELL_TOOL = {
    "name": "lab_shell",
    "description": (
        "维护工作站上的 tmux 持久会话（默认启用，绕过 labd）。"
        "open 创建、send 输入、read 读取、list 列出、close 关闭；"
        "适合交互式命令、REPL 和断线后继续跑的长任务。会话名自动加 lab- 前缀。"
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["open", "send", "read", "list", "close"]},
            "session": {
                "type": "string",
                "description": "会话名（字母/数字/./_/-，≤32）；自动加 lab- 前缀，默认 main。",
            },
            "cwd": {"type": "string", "description": "open 时的工作目录；省略时用 LAB_WORKSPACE。"},
            "command": {"type": "string", "description": "open 时可选，启动命令（bash -lc）。"},
            "text": {"type": "string", "description": "send 的文本，≤4000 字符；多行逐行发送。"},
            "enter": {"type": "boolean", "description": "send 后是否回车，默认 true。"},
            "lines": {"type": "integer", "minimum": 1, "maximum": 500, "description": "read 的行数，默认 80。"},
        },
        "required": ["action"],
    },
}


def tool_defs() -> List[Dict[str, Any]]:
    tools = list(TOOLS)
    if allow_ssh():
        tools.extend([SSH_TOOL, SHELL_TOOL])
    return tools


def tool_result(payload: Any, is_error: bool = False) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        "isError": is_error,
    }


def _stderr_text(res: Dict[str, Any]) -> str:
    return (res.get("stderr") or b"").decode("utf-8", "replace").strip()[:500]


def _win_wrapper(win_argv: List[str]) -> str:
    """Python wrapper that runs a Windows argv as labrunner and forwards output."""
    return (
        "import subprocess, sys\n"
        f"argv = {win_argv!r}\n"
        "try:\n"
        "    p = subprocess.run(argv, capture_output=True, text=True, errors='replace')\n"
        "except Exception as exc:\n"
        "    print(f'{type(exc).__name__}: {exc}', file=sys.stderr)\n"
        "    sys.exit(127)\n"
        "sys.stdout.write(p.stdout or '')\n"
        "sys.stderr.write(p.stderr or '')\n"
        "sys.exit(p.returncode)\n"
    )


def call_exec(args: Dict[str, Any]) -> Dict[str, Any]:
    code = args.get("code")
    argv = args.get("argv")
    win_argv = args.get("win_argv")
    provided = [v for v in (code, argv, win_argv) if v is not None]
    if not provided:
        raise LabError("必须提供 code、argv 或 win_argv 之一")
    if len(provided) > 1:
        raise LabError("code / argv / win_argv 只能给一个")
    if code is not None:
        if not isinstance(code, str) or not code.strip():
            raise LabError("code 必须是非空字符串")
        if len(code) > MAX_EXEC_CODE:
            raise LabError(
                f"code 超过 {MAX_EXEC_CODE} 字符；请先用 lab_put 写成 .py 文件，"
                "再用 argv 运行"
            )
        interpreter = python_base()
        if not interpreter:
            raise LabError("无法确定 Python 解释器：请设置 LAB_PYTHON，或改用 argv 显式指定")
        argv = [interpreter, "-c", code]
    elif win_argv is not None:
        if (
            not isinstance(win_argv, list)
            or not win_argv
            or not all(isinstance(a, str) and a for a in win_argv)
        ):
            raise LabError("win_argv 必须是非空字符串数组")
        if len(win_argv) > 32:
            raise LabError("win_argv 参数过多（≤32）")
        wrapper = _win_wrapper(win_argv)
        if len(wrapper) > MAX_EXEC_CODE:
            raise LabError(
                f"win_argv 组合后超过 {MAX_EXEC_CODE} 字符；"
                "请写成 .py 文件再用 argv 运行"
            )
        interpreter = python_base()
        if not interpreter:
            raise LabError("无法确定 Python 解释器：请设置 LAB_PYTHON，或改用 argv 显式指定")
        argv = [interpreter, "-c", wrapper]
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
        raise LabError("必须提供 code、argv 或 win_argv")

    job: Dict[str, Any] = {"kind": "python", "argv": argv, "class": "interactive"}
    if args.get("cwd") is not None:
        job["cwd"] = args["cwd"]
    cwd, _ = fill_defaults(job)

    timeout = _int_arg(args, "timeout_sec", 60, 1, 300)
    wait = _int_arg(args, "wait_sec", min(timeout + 5, 300), 1, 300)
    job["timeout_sec"] = timeout
    job["resources"] = {"cpu_slots": 1, "mem_mb": 1024, "gpu": 0}
    env = args.get("env")
    if env is not None and not isinstance(env, dict):
        raise LabError("env 必须是对象")
    job_env = {str(k): str(v) for k, v in (env or {}).items()}
    # The executor captures stdout as UTF-8; Python defaults to the ANSI code
    # page on Windows, which turns Chinese file names into replacement chars.
    job_env.setdefault("PYTHONIOENCODING", "utf-8")
    job["env"] = job_env

    started = time.time()
    submitted = remote_call("submit", job, timeout=60)
    job_id = submitted.get("job_id") if isinstance(submitted, dict) else None
    if not job_id:
        raise LabError(f"提交失败：{submitted}")
    waited = remote_call(
        "job.wait", {"job_id": job_id, "timeout": wait}, timeout=wait + 20
    )
    waited_job = waited.get("job") if isinstance(waited, dict) else {}
    if not isinstance(waited_job, dict):
        waited_job = {}

    logs = remote_call("job.logs", {"job_id": job_id, "tail": 400}, timeout=30)
    lines = logs.get("lines") if isinstance(logs, dict) else None
    output = "\n".join(str(line) for line in (lines or []))
    output, clipped = _clip_text(output, MAX_EXEC_OUTPUT)
    timed_out = bool(waited.get("timeout")) if isinstance(waited, dict) else False

    result: Dict[str, Any] = {
        "job_id": job_id,
        "state": waited_job.get("state"),
        "exit_code": waited_job.get("exit_code"),
        "cwd": cwd,
        "elapsed_sec": round(time.time() - started, 2),
        "timed_out": timed_out,
        "output": output,
        "truncated": bool(clipped or (logs.get("truncated") if isinstance(logs, dict) else False)),
    }
    if waited_job.get("project_id") is not None:
        result["project_id"] = waited_job["project_id"]
    if waited_job.get("error"):
        result["error"] = waited_job["error"]
    if timed_out:
        result["hint"] = "作业仍在运行；用 lab_job get/logs 继续跟踪，或用 lab_job cancel 取消。"
    return result


def call_put(args: Dict[str, Any]) -> Dict[str, Any]:
    content = args.get("content")
    if not isinstance(content, str):
        raise LabError("content 必须是字符串")
    path = args.get("path")
    if not isinstance(path, str):
        raise LabError("path 必须是字符串")
    target = resolve_workspace_path(path)
    encoding = str(args.get("encoding") or "utf-8").strip().lower()
    if encoding == "base64":
        try:
            data = base64.b64decode(content.encode("ascii"), validate=True)
        except (binascii.Error, UnicodeEncodeError):
            raise LabError("content 不是合法 base64") from None
    elif encoding in ("utf-8", "utf8"):
        data = content.encode("utf-8")
    else:
        raise LabError(f"不支持的 encoding：{encoding}（utf-8 / base64）")

    limit = xfer_limit_mb() * 1024 * 1024
    if len(data) > limit:
        raise LabError(f"文件 {len(data)} 字节，超过 {xfer_limit_mb()} MB 上限")
    if "\x00" in target["posix"]:
        raise LabError("path 包含 NUL")

    quoted = shlex.quote(target["posix"])
    parts: List[str] = []
    if args.get("mkdir"):
        parent = posixpath.dirname(target["posix"])
        parts.append(f"mkdir -p {shlex.quote(parent)}")
    if not args.get("overwrite", False):
        parts.append(f"if [ -e {quoted} ]; then echo FILE_EXISTS >&2; exit 17; fi")
    parts.append(f"cat > {quoted}")
    res = ssh_exec("; ".join(parts), timeout=120, input_bytes=data)
    if res["timed_out"]:
        raise LabError("上传超时")
    if res["exit_code"] == 17:
        raise LabError(f"目标已存在（overwrite=false）：{target['win']}")
    if res["exit_code"] != 0:
        raise LabError(f"上传失败：{_stderr_text(res) or res['exit_code']}")
    return {
        "path": target["win"],
        "posix": target["posix"],
        "bytes": len(data),
    }


def _decode_text(data: bytes) -> Optional[str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if "\x00" in text else text


def call_get(args: Dict[str, Any]) -> Dict[str, Any]:
    path = args.get("path")
    if not isinstance(path, str):
        raise LabError("path 必须是字符串")
    target = resolve_workspace_path(path)
    limit = xfer_limit_mb() * 1024 * 1024
    max_bytes = args.get("max_bytes")
    if max_bytes is None:
        max_bytes = limit
    else:
        try:
            max_bytes = int(max_bytes)
        except (TypeError, ValueError):
            raise LabError("max_bytes 必须是整数") from None
        if max_bytes < 1:
            raise LabError("max_bytes 必须大于 0")
        max_bytes = min(max_bytes, limit)

    quoted = shlex.quote(target["posix"])
    cmd = (
        f"if [ ! -f {quoted} ]; then echo NOT_A_FILE >&2; exit 18; fi; "
        f"head -c {max_bytes + 1} {quoted}"
    )
    res = ssh_exec(cmd, timeout=120)
    if res["timed_out"]:
        raise LabError("读取超时")
    if res["exit_code"] == 18:
        raise LabError(f"文件不存在或不是普通文件：{target['win']}")
    if res["exit_code"] != 0:
        raise LabError(f"读取失败：{_stderr_text(res) or res['exit_code']}")

    data = res["stdout"]
    truncated = len(data) > max_bytes
    if truncated:
        data = data[:max_bytes]

    encoding = str(args.get("encoding") or "auto").strip().lower()
    if encoding not in ("auto", "utf-8", "utf8", "base64"):
        raise LabError(f"不支持的 encoding：{encoding}（auto / utf-8 / base64）")
    text = _decode_text(data)
    if encoding in ("utf-8", "utf8") or (encoding == "auto" and text is not None):
        return {
            "path": target["win"],
            "encoding": "utf-8",
            "text": text if text is not None else data.decode("utf-8", "replace"),
            "bytes": len(data),
            "truncated": truncated,
        }
    return {
        "path": target["win"],
        "encoding": "base64",
        "data": base64.b64encode(data).decode("ascii"),
        "bytes": len(data),
        "truncated": truncated,
    }


def call_ssh(args: Dict[str, Any]) -> Dict[str, Any]:
    if not allow_ssh():
        raise LabError("lab_ssh 已禁用：LAB_DISABLE_SSH=1")
    command = args.get("command")
    if not isinstance(command, str) or not command.strip():
        raise LabError("command 必须是非空字符串")
    timeout = _int_arg(args, "timeout_sec", 60, 1, 600)
    raw_cwd = args.get("cwd")
    if raw_cwd is not None and not isinstance(raw_cwd, str):
        raise LabError("cwd 必须是字符串")
    cwd = resolve_ssh_cwd(raw_cwd or "")
    remote = f"cd {shlex.quote(cwd)} && {command}" if cwd else command

    started = time.time()
    res = ssh_exec(remote, timeout=timeout)
    stdout, cut_out = _clip_text(res["stdout"].decode("utf-8", "replace"), MAX_SSH_STDOUT)
    stderr, cut_err = _clip_text(res["stderr"].decode("utf-8", "replace"), MAX_SSH_STDERR)
    result: Dict[str, Any] = {
        "exit_code": res["exit_code"],
        "stdout": stdout,
        "stderr": stderr,
        "cwd": cwd or None,
        "timed_out": res["timed_out"],
        "duration_sec": round(time.time() - started, 2),
    }
    if cut_out or cut_err:
        result["truncated"] = True
    if res["timed_out"]:
        result["hint"] = "本地已按超时断开；远端进程可能仍在运行。"
    return result


def shell_session_name(raw: Any) -> str:
    value = str(raw or "main").strip() or "main"
    if len(value) > 32:
        raise LabError("session 名过长（≤32）")
    if not re.match(r"^[A-Za-z0-9._-]+$", value):
        raise LabError("session 只能含字母/数字/./_/-")
    return value if value.startswith("lab-") else "lab-" + value


def call_shell(args: Dict[str, Any]) -> Dict[str, Any]:
    if not allow_ssh():
        raise LabError("lab_shell 已禁用：LAB_DISABLE_SSH=1")
    action = str(args.get("action") or "").strip()
    if action == "list":
        cmd = (
            "command -v tmux >/dev/null 2>&1 || { echo NO_TMUX >&2; exit 21; }; "
            "tmux list-sessions -F "
            "'#{session_name} #{session_created} #{session_attached} #{pane_current_command}' "
            "2>/dev/null || true"
        )
        res = ssh_exec(cmd, timeout=30)
        if res["exit_code"] == 21:
            raise LabError("工作站未安装 tmux")
        if res["timed_out"]:
            raise LabError("列出会话超时")
        if res["exit_code"] != 0:
            raise LabError(f"列出会话失败：{_stderr_text(res) or res['exit_code']}")
        sessions = []
        for line in res["stdout"].decode("utf-8", "replace").splitlines():
            if not line.startswith("lab-"):
                continue
            parts = line.split(" ", 3)
            if len(parts) < 4:
                continue
            sessions.append({
                "session": parts[0],
                "created": parts[1],
                "attached": parts[2] == "1",
                "command": parts[3],
            })
        return {"sessions": sessions}

    session = shell_session_name(args.get("session"))
    quoted = shlex.quote(session)
    guard = (
        "command -v tmux >/dev/null 2>&1 || { echo NO_TMUX >&2; exit 21; }; "
        f"tmux has-session -t {quoted} 2>/dev/null || {{ echo NO_SESSION >&2; exit 20; }}"
    )

    if action == "open":
        cwd = resolve_ssh_cwd(str(args.get("cwd") or ""))
        command = args.get("command")
        if command is not None and not isinstance(command, str):
            raise LabError("command 必须是字符串")
        check = (
            "command -v tmux >/dev/null 2>&1 || { echo NO_TMUX >&2; exit 21; }; "
            f"tmux has-session -t {quoted} 2>/dev/null && {{ echo EXISTS >&2; exit 19; }}; true"
        )
        new = f"tmux new-session -d -s {quoted}"
        if cwd:
            new += f" -c {shlex.quote(cwd)}"
        if command and command.strip():
            new += " bash -lc " + shlex.quote(command)
        parts = [
            check,
            new,
            f"tmux set-option -t {quoted} remain-on-exit on",
            f"tmux display-message -p -t {quoted} '#{{pane_current_path}}'",
        ]
        res = ssh_exec("; ".join(parts), timeout=30)
        if res["exit_code"] == 21:
            raise LabError("工作站未安装 tmux")
        if res["exit_code"] == 19:
            raise LabError(f"会话已存在：{session}（先 close 或换 session）")
        if res["timed_out"]:
            raise LabError("创建会话超时")
        if res["exit_code"] != 0:
            raise LabError(f"创建会话失败：{_stderr_text(res) or res['exit_code']}")
        actual_cwd = res["stdout"].decode("utf-8", "replace").strip().splitlines()
        return {
            "session": session,
            "cwd": (actual_cwd[-1] if actual_cwd else cwd) or None,
            "command": command or None,
            "created": True,
        }

    if action == "send":
        text = args.get("text")
        if not isinstance(text, str) or not text:
            raise LabError("text 必须是非空字符串")
        if len(text) > MAX_SHELL_TEXT:
            raise LabError(f"text 超过 {MAX_SHELL_TEXT} 字符")
        enter = bool(args.get("enter", True))
        lines = text.split("\n")
        parts = [guard]
        for i, line in enumerate(lines):
            parts.append(f"tmux send-keys -t {quoted} -l -- {shlex.quote(line)}")
            if enter or i < len(lines) - 1:
                parts.append(f"tmux send-keys -t {quoted} Enter")
        res = ssh_exec("; ".join(parts), timeout=30)
        if res["exit_code"] == 21:
            raise LabError("工作站未安装 tmux")
        if res["exit_code"] == 20:
            raise LabError(f"会话不存在：{session}（先 open）")
        if res["timed_out"]:
            raise LabError("发送超时")
        if res["exit_code"] != 0:
            raise LabError(f"发送失败：{_stderr_text(res) or res['exit_code']}")
        return {"session": session, "bytes": len(text.encode("utf-8")), "enter": enter}

    if action == "read":
        line_count = _int_arg(args, "lines", 80, 1, MAX_SHELL_LINES)
        cmd = f"{guard}; tmux capture-pane -p -J -t {quoted} -S -{line_count}"
        res = ssh_exec(cmd, timeout=30)
        if res["exit_code"] == 21:
            raise LabError("工作站未安装 tmux")
        if res["exit_code"] == 20:
            raise LabError(f"会话不存在：{session}")
        if res["timed_out"]:
            raise LabError("读取会话超时")
        if res["exit_code"] != 0:
            raise LabError(f"读取会话失败：{_stderr_text(res) or res['exit_code']}")
        raw = res["stdout"].decode("utf-8", "replace").rstrip()
        text, clipped = _clip_text(raw, MAX_SHELL_OUTPUT)
        return {"session": session, "lines": line_count, "text": text, "truncated": clipped}

    if action == "close":
        cmd = (
            "command -v tmux >/dev/null 2>&1 || { echo NO_TMUX >&2; exit 21; }; "
            f"tmux kill-session -t {quoted} 2>/dev/null || {{ echo NO_SESSION >&2; exit 20; }}"
        )
        res = ssh_exec(cmd, timeout=30)
        if res["exit_code"] == 21:
            raise LabError("工作站未安装 tmux")
        if res["exit_code"] == 20:
            return {"session": session, "closed": False}
        if res["timed_out"]:
            raise LabError("关闭会话超时")
        if res["exit_code"] != 0:
            raise LabError(f"关闭会话失败：{_stderr_text(res) or res['exit_code']}")
        return {"session": session, "closed": True}

    raise LabError(f"未知 action：{action}（open/send/read/list/close）")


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

                # Same UTF-8 stdout fix as lab_exec; explicit caller values win.
                if job.get("kind") == "python":
                    raw_env = job.get("env")
                    if raw_env is None:
                        raw_env = {}
                    if isinstance(raw_env, dict):
                        merged = {str(k): str(v) for k, v in raw_env.items()}
                        merged.setdefault("PYTHONIOENCODING", "utf-8")
                        job["env"] = merged

                cwd, _ = fill_defaults(job)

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
        if name == "lab_exec":
            return tool_result(call_exec(args))
        if name == "lab_put":
            return tool_result(call_put(args))
        if name == "lab_get":
            return tool_result(call_get(args))
        if name == "lab_ssh":
            return tool_result(call_ssh(args))
        if name == "lab_shell":
            return tool_result(call_shell(args))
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
            result = {"tools": tool_defs()}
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

"""Job policy: typed jobs, path checks, soft-management decisions.

This is deliberately conservative but *not* a hard security boundary:
members with root can bypass it.  The goal is to stop agent accidents and
make every mediated action auditable.
"""
from __future__ import annotations

import ntpath
import os
import posixpath
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .config import Config

# `container` was advertised but never validated: argv[0] could be any executable
# (cmd.exe / powershell.exe), which made the "typed job" boundary meaningless.
# Removed until there is a real image/executable allowlist.
ALLOWED_KINDS = {"matlab", "python", "shell"}
CLASSES = {"interactive", "cpu", "gpu", "batch", "io"}


@dataclass
class Decision:
    allow: bool
    decision: str  # allow | warn | ask | deny
    reasons: List[str] = field(default_factory=list)
    normalized: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "allow": self.allow,
            "decision": self.decision,
            "reasons": self.reasons,
            "normalized": self.normalized,
        }


def _is_under(path: str, root: str) -> bool:
    path = path.rstrip("\\/")
    root = root.rstrip("\\/")
    if not root:
        return False
    return path == root or path.lower().startswith(root.lower() + "\\") or path.startswith(root + "/")


def _norm_windows(path: str) -> str:
    return ntpath.normpath(path)


def _norm_linux(path: str) -> str:
    return posixpath.normpath(path)


def _derive_windows_root(linux_root: str) -> str:
    """Best-effort /mnt/<letter>/... -> <LETTER>:\\... for existing installs.

    New configs should set lab_root_windows explicitly; the fallback keeps
    older labd.json files (which only had lab_root) working.
    """
    m = re.match(r"^/mnt/([A-Za-z])/(.*)$", (linux_root or "").rstrip("/"))
    if not m:
        return ""
    return m.group(1).upper() + ":\\" + m.group(2).replace("/", "\\")


def _member_from_windows_path(path: str, root: str) -> Optional[str]:
    """Return the member directory name under the configured Windows data root."""
    if not root:
        return None
    norm = _norm_windows(path)
    root_norm = _norm_windows(root)
    low = norm.lower()
    prefix = root_norm.lower()
    if low == prefix:
        return None
    if not low.startswith(prefix + "\\"):
        return None
    rest = norm[len(root_norm) + 1 :]
    return rest.split("\\", 1)[0] or None


def _member_from_linux_path(path: str, root: str) -> Optional[str]:
    """Return the member directory name under the configured Linux data root."""
    if not root:
        return None
    norm = _norm_linux(path)
    root_norm = _norm_linux(root)
    if norm == root_norm:
        return None
    if not norm.startswith(root_norm + "/"):
        return None
    rest = norm[len(root_norm) + 1 :]
    return rest.split("/", 1)[0] or None


def validate_submit(user: dict, params: Dict[str, Any], config: Config) -> Decision:
    reasons: List[str] = []
    kind = str(params.get("kind", "")).strip()
    if kind not in ALLOWED_KINDS:
        return Decision(False, "deny", [f"kind '{kind}' 不允许（允许：{sorted(ALLOWED_KINDS)}）"])
    if kind == "matlab" and user.get("role") != "admin":
        return Decision(False, "deny", [
            "MATLAB 需要管理员 Windows 账户的许可证；请用 `labctl run matlab`（走 legacy worker）"
        ])

    if kind == "shell" and user["role"] != "admin":
        return Decision(False, "deny", ["shell 作业仅管理员可用；成员请用 matlab/python/container"])

    argv = params.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        return Decision(False, "deny", ["argv 必须是非空字符串数组"])
    if len(argv) > int(config.policy.get("max_args", 64)):
        return Decision(False, "deny", ["argv 参数过多"])
    if any(len(a) > int(config.policy.get("max_arg_len", 4096)) for a in argv):
        return Decision(False, "deny", ["单个参数过长"])
    if any("\x00" in a for a in argv):
        return Decision(False, "deny", ["参数包含 NUL"])

    cwd = str(params.get("cwd", "")).strip()
    if not cwd:
        return Decision(False, "deny", ["缺少 cwd"])
    win_cwd = _norm_windows(cwd) if (":" in cwd or cwd.startswith("\\")) else cwd
    linux_cwd = _norm_linux(cwd) if cwd.startswith("/") else cwd

    allowed_roots = [str(r) for r in config.policy.get("allowed_roots", [])]
    if not any(_is_under(win_cwd, r) or _is_under(linux_cwd, r) for r in allowed_roots):
        return Decision(False, "deny", [f"cwd 不在允许的根目录：{allowed_roots}"])
    for deny in config.policy.get("deny_roots", []):
        if _is_under(linux_cwd, str(deny)) or _is_under(win_cwd, str(deny)):
            return Decision(False, "deny", [f"cwd 命中禁止路径：{deny}"])

    # Typed executables.
    exe = argv[0]
    if kind == "matlab":
        if _norm_windows(exe).lower() != _norm_windows(config.matlab).lower():
            return Decision(False, "deny", [f"matlab 解释器必须是 {config.matlab}"])
    elif kind == "python":
        py_roots = [config.python.get("base", ""), config.python.get("envs", "")]
        if not any(r and _is_under(_norm_windows(exe), r) for r in py_roots):
            return Decision(False, "deny", [f"python 解释器必须位于 {py_roots}"])

    # Cross-user path detection (soft management).
    win_root = config.lab_root_windows or _derive_windows_root(config.lab_root)
    member = (
        _member_from_windows_path(win_cwd, win_root)
        or _member_from_linux_path(linux_cwd, config.lab_root)
    )
    if member and member.lower() not in (user["name"].lower(), "public", "shared"):
        reasons.append(f"cwd 位于其他成员目录：{member}")
        # P1: allow with a warning.  P2 can upgrade to ask/deny via config.
        decision = "warn"
    else:
        decision = "allow"

    cls = str(params.get("class", "cpu")).strip()
    if cls not in CLASSES:
        return Decision(False, "deny", [f"class '{cls}' 不允许（允许：{sorted(CLASSES)}）"])

    timeout = params.get("timeout_sec")
    if timeout is not None:
        try:
            timeout = int(timeout)
        except (TypeError, ValueError):
            return Decision(False, "deny", ["timeout_sec 必须是整数"])
        if timeout <= 0 or timeout > int(config.policy.get("max_timeout_sec", 72 * 3600)):
            return Decision(False, "deny", ["timeout_sec 超出允许范围"])

    resources = params.get("resources") or {}
    if not isinstance(resources, dict):
        return Decision(False, "deny", ["resources 必须是对象"])
    try:
        cpu = int(resources.get("cpu_slots", 1))
        mem = int(resources.get("mem_mb", 1024))
        gpu = int(resources.get("gpu", 0))
    except (TypeError, ValueError):
        return Decision(False, "deny", ["resources 字段必须是整数"])
    if cpu <= 0 or cpu > 64 or mem <= 0 or gpu < 0 or gpu > 1:
        return Decision(False, "deny", ["resources 超出范围"])
    if gpu and cls != "gpu":
        reasons.append("声明了 GPU，但 class 不是 gpu；按 gpu 处理")
        cls = "gpu"

    normalized = {
        "kind": kind,
        "argv": argv,
        "cwd": cwd,
        "class": cls,
        "timeout_sec": timeout,
        "resources": {"cpu_slots": cpu, "mem_mb": mem, "gpu": gpu},
    }
    return Decision(True, decision, reasons, normalized)


def check_path(user: dict, path: str, config: Config, write: bool = True) -> Decision:
    """Generic path check for future lab_exec / cleanup operations."""
    win = _norm_windows(path) if (":" in path or path.startswith("\\")) else path
    lin = _norm_linux(path) if path.startswith("/") else path
    allowed_roots = [str(r) for r in config.policy.get("allowed_roots", [])]
    if not any(_is_under(win, r) or _is_under(lin, r) for r in allowed_roots):
        return Decision(False, "deny", [f"路径不在允许的根目录：{path}"])
    win_root = config.lab_root_windows or _derive_windows_root(config.lab_root)
    member = _member_from_windows_path(win, win_root) or _member_from_linux_path(lin, config.lab_root)
    if member and member.lower() not in (user["name"].lower(), "public", "shared"):
        return Decision(True, "warn", [f"跨成员路径：{member}"])
    return Decision(True, "allow", [])

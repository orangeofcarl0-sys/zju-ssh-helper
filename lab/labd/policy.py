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
ALLOWED_KINDS = {"matlab", "python", "shell", "win_exec"}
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
        return Decision(False, "deny", ["shell 作业仅管理员可用；成员请用 python"])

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

    # Optional agent metadata (audit only; authorization is still the uid/role).
    origin = params.get("origin")
    request_id = params.get("request_id")
    requested_by = params.get("requested_by")
    for name, value in (("origin", origin), ("request_id", request_id), ("requested_by", requested_by)):
        if value is not None and (not isinstance(value, str) or len(value) > 128):
            return Decision(False, "deny", [f"{name} 必须是不超过 128 字符的字符串"])

    snapshot = None
    if kind == "win_exec":
        if user.get("role") not in ("operator", "admin"):
            return Decision(False, "deny", ["win_exec 仅运维 operator/管理员可提交"])
        win_cfg = config.policy.get("win_exec") or {}
        if not isinstance(win_cfg, dict):
            return Decision(False, "deny", ["policy.win_exec 配置无效"])
        if params.get("env"):
            return Decision(False, "deny", ["win_exec 不允许设置 env（避免 PATH 注入）"])
        exe = argv[0]
        if not (ntpath.isabs(exe) or exe.startswith("\\\\")):
            return Decision(False, "deny", ["win_exec 的 argv[0] 必须是绝对路径"])
        exe_norm = _norm_windows(exe)
        deny_names = {str(name).lower() for name in win_cfg.get("deny", [])}
        if ntpath.basename(exe_norm).lower() in deny_names:
            return Decision(False, "deny", [f"win_exec 禁止执行 {ntpath.basename(exe_norm)}"])
        allowed = []
        for paths in (win_cfg.get("allowed") or {}).values():
            allowed.extend(str(item) for item in paths)
        if not any(exe_norm.lower() == _norm_windows(item).lower() for item in allowed):
            return Decision(False, "deny", ["win_exec argv[0] 不在允许的可执行文件清单中"])

        raw_paths = params.get("snapshot_paths") or []
        if not isinstance(raw_paths, list) or not all(isinstance(item, str) for item in raw_paths):
            return Decision(False, "deny", ["snapshot_paths 必须是字符串数组"])
        max_paths = int(win_cfg.get("max_snapshot_paths", 8))
        if len(raw_paths) > max_paths:
            return Decision(False, "deny", [f"snapshot_paths 最多 {max_paths} 个"])
        normalized_paths = []
        for item in raw_paths:
            if not (ntpath.isabs(item) or item.startswith("\\\\")):
                return Decision(False, "deny", ["snapshot_paths 必须是绝对路径"])
            path_norm = _norm_windows(item)
            if not _is_under(path_norm, win_cwd):
                return Decision(False, "deny", [f"snapshot 路径必须在 cwd 下：{path_norm}"])
            normalized_paths.append(path_norm)
        try:
            max_bytes = int(params.get("snapshot_max_bytes") or win_cfg.get("max_snapshot_bytes", 0))
        except (TypeError, ValueError):
            return Decision(False, "deny", ["snapshot_max_bytes 必须是整数"])
        cap = int(win_cfg.get("max_snapshot_bytes", 0))
        if max_bytes <= 0 or (cap and max_bytes > cap):
            return Decision(False, "deny", ["snapshot_max_bytes 超出允许范围"])
        auto_rollback = params.get("snapshot_auto_rollback", False)
        if not isinstance(auto_rollback, bool):
            return Decision(False, "deny", ["snapshot_auto_rollback 必须是布尔值"])
        if normalized_paths:
            snapshot = {
                "paths": normalized_paths,
                "max_bytes": max_bytes,
                "auto_rollback": auto_rollback,
            }

    # Python jobs may also snapshot cwd (agent T2 workspace installs).
    if kind == "python" and params.get("snapshot_paths"):
        if user.get("role") not in ("operator", "admin"):
            return Decision(False, "deny", ["只有 operator/管理员可以为 Python 作业请求快照"])
        win_cfg = config.policy.get("win_exec") or {}
        raw_paths = params.get("snapshot_paths") or []
        if not isinstance(raw_paths, list) or not all(isinstance(item, str) for item in raw_paths):
            return Decision(False, "deny", ["snapshot_paths 必须是字符串数组"])
        max_paths = int(win_cfg.get("max_snapshot_paths", 8))
        if len(raw_paths) > max_paths:
            return Decision(False, "deny", [f"snapshot_paths 最多 {max_paths} 个"])
        normalized_paths = []
        for item in raw_paths:
            if not (ntpath.isabs(item) or item.startswith("\\")):
                return Decision(False, "deny", ["snapshot_paths 必须是绝对路径"])
            path_norm = _norm_windows(item)
            if not _is_under(path_norm, win_cwd):
                return Decision(False, "deny", [f"snapshot 路径必须在 cwd 下：{path_norm}"])
            normalized_paths.append(path_norm)
        try:
            max_bytes = int(params.get("snapshot_max_bytes") or win_cfg.get("max_snapshot_bytes", 0))
        except (TypeError, ValueError):
            return Decision(False, "deny", ["snapshot_max_bytes 必须是整数"])
        cap = int(win_cfg.get("max_snapshot_bytes", 0))
        if max_bytes <= 0 or (cap and max_bytes > cap):
            return Decision(False, "deny", ["snapshot_max_bytes 超出允许范围"])
        auto_rollback = params.get("snapshot_auto_rollback", False)
        if not isinstance(auto_rollback, bool):
            return Decision(False, "deny", ["snapshot_auto_rollback 必须是布尔值"])
        if normalized_paths:
            snapshot = {
                "paths": normalized_paths,
                "max_bytes": max_bytes,
                "auto_rollback": auto_rollback,
            }

    # Typed executables.
    exe = argv[0]
    if kind == "matlab":
        if _norm_windows(exe).lower() != _norm_windows(config.matlab).lower():
            return Decision(False, "deny", [f"matlab 解释器必须是 {config.matlab}"])
    elif kind == "python":
        py_roots = [config.python.get("base", ""), config.python.get("envs", "")]
        if not any(r and _is_under(_norm_windows(exe), r) for r in py_roots):
            return Decision(False, "deny", [f"python 解释器必须位于 {py_roots}"])
        # Agent workspace installs (T2) are snapshot-backed: keep pip's target
        # strictly under cwd and reject install modes that escape the snapshot.
        if params.get("snapshot_paths"):
            forbidden = {
                "--user", "--prefix", "--index-url", "--extra-index-url",
                "--trusted-host", "--find-links",
            }
            for index, arg in enumerate(argv):
                name, sep, value = arg.partition("=")
                if name in forbidden:
                    return Decision(False, "deny", [f"带快照的 python 作业禁止 {name}"])
                if name in ("--target", "-t"):
                    target = value if sep else (argv[index + 1] if index + 1 < len(argv) else "")
                    if not target:
                        return Decision(False, "deny", ["--target 缺少路径"])
                    target_norm = _norm_windows(target)
                    if not (ntpath.isabs(target_norm) or target_norm.startswith("\\\\")):
                        target_norm = _norm_windows(ntpath.join(win_cwd, target_norm))
                    if not _is_under(target_norm, win_cwd):
                        return Decision(False, "deny", ["--target 必须在 cwd 下"])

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
        "origin": str(origin or ""),
        "request_id": str(request_id or ""),
        "requested_by": str(requested_by or ""),
        "snapshot": snapshot,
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

"""Configuration loading (JSON; stdlib only)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict


DEFAULTS: Dict[str, Any] = {
    "db": "/var/lib/labd/labd.db",
    "socket": "/run/labd/labd.sock",
    "log_dir": "/var/log/labd",
    "lab_root": "/mnt/lab-data",
    # Empty means "derive from lab_root when it looks like /mnt/<letter>/...".
    # install-wsl.sh renders an explicit value for new installs.
    "lab_root_windows": "",
    "public_root": "/mnt/lab-data/Public",
    "admin_uid": 1000,
    "executor_name": "labexec",
    "capacity": {"cpu_slots": 28, "gpu_slots": 1, "max_jobs": 1},
    "python": {
        "base": r"D:\Python\python.exe",
        "envs": r"C:\Users\Public\.conda\envs",
    },
    "matlab": r"C:\Program Files\MATLAB\R2024b\bin\matlab.exe",
    "policy": {
        "allowed_roots": [
            r"D:\lab-data",
            r"C:\ProgramData\lab",
            "/mnt/lab-data",
            "/tmp",
        ],
        "deny_roots": ["/etc", "/usr", "/bin", "/sbin", "/boot", "/dev", "/proc", "/sys"],
        "max_args": 64,
        "max_arg_len": 4096,
        "max_timeout_sec": 72 * 3600,
    },
    # 不设保留策略时 jobs/events/日志会无限增长，最终磁盘满 → 作业写入失败。
    # keep_last 是下限保护：无论多久，最近 N 条作业记录不删。
    "retention": {
        "jobs_days": 30,
        "events_days": 14,
        "keep_last": 200,
    },
}


@dataclass
class Config:
    db: str = DEFAULTS["db"]
    socket: str = DEFAULTS["socket"]
    log_dir: str = DEFAULTS["log_dir"]
    lab_root: str = DEFAULTS["lab_root"]
    lab_root_windows: str = DEFAULTS["lab_root_windows"]
    public_root: str = DEFAULTS["public_root"]
    admin_uid: int = DEFAULTS["admin_uid"]
    executor_name: str = DEFAULTS["executor_name"]
    capacity: Dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["capacity"]))
    python: Dict[str, str] = field(default_factory=lambda: dict(DEFAULTS["python"]))
    matlab: str = DEFAULTS["matlab"]
    policy: Dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["policy"]))
    retention: Dict[str, Any] = field(default_factory=lambda: dict(DEFAULTS["retention"]))

    @classmethod
    def load(cls, path: str | None) -> "Config":
        data: Dict[str, Any] = {}
        if path and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        merged = _merge(DEFAULTS, data)
        return cls(
            db=merged["db"],
            socket=merged["socket"],
            log_dir=merged["log_dir"],
            lab_root=merged["lab_root"],
            lab_root_windows=merged["lab_root_windows"],
            public_root=merged["public_root"],
            admin_uid=int(merged["admin_uid"]),
            executor_name=merged["executor_name"],
            capacity=merged["capacity"],
            python=merged["python"],
            matlab=merged["matlab"],
            policy=merged["policy"],
            retention=merged["retention"],
        )


def _merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out

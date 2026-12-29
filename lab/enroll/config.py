"""Configuration for the lab-enroll service (JSON, stdlib only)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

DEFAULT_CONFIG_PATH = "/etc/lab/enroll.json"

# System / service identities that must never be created or enrolled through
# self-service. Real deployments can extend this list in config.json.
DEFAULT_RESERVED_USERS = (
    "root",
    "daemon",
    "bin",
    "sys",
    "sync",
    "games",
    "man",
    "lp",
    "mail",
    "news",
    "uucp",
    "proxy",
    "www-data",
    "backup",
    "list",
    "irc",
    "_apt",
    "nobody",
    "systemd-network",
    "systemd-resolve",
    "messagebus",
    "sshd",
    "labadmin",
    "labexec",
    "labops",
    "labrunner",
    "labtest",
    "publicuser",
    "labuser1",
)

DEFAULT_DENY_GROUPS = ("sudo", "admin", "wheel", "labusers")


class ConfigError(ValueError):
    pass


def _as_int(value: Any, name: str, *, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ConfigError(f"{name} 必须是整数")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name} 必须是整数") from exc
    if parsed < minimum or parsed > maximum:
        raise ConfigError(f"{name} 必须在 {minimum}..{maximum} 之间")
    return parsed


def _as_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{name} 必须是非空字符串")
    return value.strip()


def _as_str_list(value: Any, name: str) -> List[str]:
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",") if part.strip()]
    if not isinstance(value, (list, tuple)):
        raise ConfigError(f"{name} 必须是字符串数组")
    return [str(item).strip() for item in value if str(item).strip()]


@dataclass
class Config:
    bind: str = "0.0.0.0"
    port: int = 8787
    tls_cert: str = "/etc/lab/enroll/tls/cert.pem"
    tls_key: str = "/etc/lab/enroll/tls/key.pem"
    state_dir: str = "/var/lib/lab/enroll"
    package_path: str = "/opt/lab/enroll/group.zip"
    workspace_root_linux: str = "/mnt/d/lab-data"
    workspace_root_windows: str = r"D:\lab-data"
    home_root: str = "/home"
    member_group: str = "labmembers"
    deny_groups: List[str] = field(default_factory=lambda: list(DEFAULT_DENY_GROUPS))
    reserved_users: List[str] = field(default_factory=lambda: list(DEFAULT_RESERVED_USERS))
    invite_ttl_hours: int = 72
    max_body_bytes: int = 32768
    max_failed_per_minute: int = 10
    package_token_ttl_minutes: int = 15
    lab_host: str = "192.0.2.10"
    ssh_port: int = 2222
    host_public_key_path: str = "/etc/ssh/ssh_host_ed25519_key.pub"
    labctl_relpath: str = "Public/Tools/labctl.sh"

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "Config":
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ConfigError("配置必须是 JSON 对象")
        cfg = cls()
        if "bind" in data:
            cfg.bind = _as_str(data["bind"], "bind")
        if "port" in data:
            cfg.port = _as_int(data["port"], "port", minimum=1, maximum=65535)
        if "tls_cert" in data:
            cfg.tls_cert = _as_str(data["tls_cert"], "tls_cert")
        if "tls_key" in data:
            cfg.tls_key = _as_str(data["tls_key"], "tls_key")
        if "state_dir" in data:
            cfg.state_dir = _as_str(data["state_dir"], "state_dir")
        if "package_path" in data:
            cfg.package_path = _as_str(data["package_path"], "package_path")
        if "workspace_root_linux" in data:
            cfg.workspace_root_linux = _as_str(data["workspace_root_linux"], "workspace_root_linux")
        if "workspace_root_windows" in data:
            cfg.workspace_root_windows = _as_str(data["workspace_root_windows"], "workspace_root_windows")
        if "home_root" in data:
            cfg.home_root = _as_str(data["home_root"], "home_root")
        if "member_group" in data:
            cfg.member_group = _as_str(data["member_group"], "member_group")
        if "deny_groups" in data:
            cfg.deny_groups = _as_str_list(data["deny_groups"], "deny_groups")
        if "reserved_users" in data:
            cfg.reserved_users = _as_str_list(data["reserved_users"], "reserved_users")
        if "invite_ttl_hours" in data:
            cfg.invite_ttl_hours = _as_int(
                data["invite_ttl_hours"], "invite_ttl_hours", minimum=1, maximum=24 * 365
            )
        if "max_body_bytes" in data:
            cfg.max_body_bytes = _as_int(data["max_body_bytes"], "max_body_bytes", minimum=1024, maximum=1024 * 1024)
        if "max_failed_per_minute" in data:
            cfg.max_failed_per_minute = _as_int(
                data["max_failed_per_minute"], "max_failed_per_minute", minimum=1, maximum=10000
            )
        if "package_token_ttl_minutes" in data:
            cfg.package_token_ttl_minutes = _as_int(
                data["package_token_ttl_minutes"], "package_token_ttl_minutes", minimum=1, maximum=1440
            )
        if "lab_host" in data:
            cfg.lab_host = _as_str(data["lab_host"], "lab_host")
        if "ssh_port" in data:
            cfg.ssh_port = _as_int(data["ssh_port"], "ssh_port", minimum=1, maximum=65535)
        if "host_public_key_path" in data:
            cfg.host_public_key_path = _as_str(data["host_public_key_path"], "host_public_key_path")
        if "labctl_relpath" in data:
            cfg.labctl_relpath = str(data["labctl_relpath"] or "").strip()
        return cfg

    @property
    def db_path(self) -> str:
        return os.path.join(self.state_dir, "enroll.sqlite3")

    @property
    def audit_path(self) -> str:
        return os.path.join(self.state_dir, "audit.jsonl")

    @property
    def server_url(self) -> str:
        return f"https://{self.lab_host}:{self.port}"


def config_path_from_env(env: Optional[Dict[str, str]] = None) -> str:
    env = os.environ if env is None else env
    return env.get("LAB_ENROLL_CONFIG") or DEFAULT_CONFIG_PATH


def load_config(path: Optional[str] = None) -> Config:
    path = path or config_path_from_env()
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"找不到配置文件：{path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件不是合法 JSON：{path}: {exc}") from exc
    return Config.from_dict(raw)

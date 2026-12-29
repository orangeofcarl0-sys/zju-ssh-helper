"""Configuration and private policy loading for lab-mail (stdlib only)."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_CONFIG_PATH = "/etc/lab/mail.json"
USERNAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
STUDENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
)
ROSTER_ACTIONS = frozenset({"invite_new", "invite_new_device", "faq"})
FAQ_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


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


def _as_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{name} 必须是 true/false")
    return value


def _as_str(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{name} 必须是非空字符串")
    return value.strip()


def _as_email(value: Any, name: str) -> str:
    email = str(value or "").strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise ConfigError(f"{name} 不是合法邮箱地址")
    return email


@dataclass
class MailConfig:
    state_dir: str = "/var/lib/lab/mail"
    policy_path: str = "/etc/lab/mail-policy.json"
    mailbox: str = ""
    mode: str = "observe"
    auto_invite: bool = False
    faq: bool = False
    poll_interval_seconds: int = 60
    inbox_limit: int = 20
    max_auto_replies_per_day: int = 20
    max_replies_per_sender_per_day: int = 2
    max_invites_per_sender_per_day: int = 1
    max_faq_per_sender_per_day: int = 1
    max_reply_attempts: int = 3
    max_body_chars: int = 20000
    cli_bin: str = "/opt/lab/mail/bin/agently-cli"
    cli_config_dir: str = "/var/lib/lab/mail/agent"
    cli_home: str = "/var/lib/lab/mail"
    cli_timeout_seconds: int = 60
    workdir: str = "/var/lib/lab/mail/work"
    lab_enroll_admin: str = "/opt/lab/bin/lab-enroll-admin"
    lab_enroll_config: str = "/etc/lab/enroll.json"
    lab_enroll_script: str = "/opt/lab/lib/enroll/lab_enroll.py"
    public_script_url: str = (
        "https://raw.githubusercontent.com/orangeofcarl0-sys/zju-ssh-helper/main/lab/enroll/lab_enroll.py"
    )
    invite_ttl_hours: int = 72

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "MailConfig":
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ConfigError("配置必须是 JSON 对象")
        cfg = cls()
        if "state_dir" in data:
            cfg.state_dir = _as_str(data["state_dir"], "state_dir")
        if "policy_path" in data:
            cfg.policy_path = _as_str(data["policy_path"], "policy_path")
        if "mailbox" in data and str(data.get("mailbox") or "").strip():
            cfg.mailbox = _as_email(data["mailbox"], "mailbox")
        if "mode" in data:
            cfg.mode = _as_str(data["mode"], "mode").lower()
            if cfg.mode not in ("observe", "active"):
                raise ConfigError("mode 只能是 observe 或 active")
        if "auto_invite" in data:
            cfg.auto_invite = _as_bool(data["auto_invite"], "auto_invite")
        if "faq" in data:
            cfg.faq = _as_bool(data["faq"], "faq")
        ints = (
            ("poll_interval_seconds", "poll_interval_seconds", 15, 3600, 60),
            ("inbox_limit", "inbox_limit", 1, 50, 20),
            ("max_auto_replies_per_day", "max_auto_replies_per_day", 0, 50, 20),
            ("max_replies_per_sender_per_day", "max_replies_per_sender_per_day", 0, 50, 2),
            ("max_invites_per_sender_per_day", "max_invites_per_sender_per_day", 0, 50, 1),
            ("max_faq_per_sender_per_day", "max_faq_per_sender_per_day", 0, 50, 1),
            ("max_reply_attempts", "max_reply_attempts", 1, 10, 3),
            ("max_body_chars", "max_body_chars", 1000, 200000, 20000),
            ("cli_timeout_seconds", "cli_timeout_seconds", 5, 600, 60),
            ("invite_ttl_hours", "invite_ttl_hours", 1, 8760, 72),
        )
        for key, name, lo, hi, _default in ints:
            if key in data:
                setattr(cfg, key, _as_int(data[key], name, minimum=lo, maximum=hi))
        strs = (
            "cli_bin",
            "cli_config_dir",
            "cli_home",
            "workdir",
            "lab_enroll_admin",
            "lab_enroll_config",
            "lab_enroll_script",
            "public_script_url",
        )
        for key in strs:
            if key in data:
                setattr(cfg, key, _as_str(data[key], key))
        return cfg

    @property
    def db_path(self) -> str:
        return os.path.join(self.state_dir, "mail.sqlite3")

    @property
    def audit_path(self) -> str:
        return os.path.join(self.state_dir, "audit.jsonl")

    @property
    def pending_dir(self) -> str:
        return os.path.join(self.state_dir, "pending")


def config_path_from_env(env: Optional[Dict[str, str]] = None) -> str:
    env = os.environ if env is None else env
    return env.get("LAB_MAIL_CONFIG") or DEFAULT_CONFIG_PATH


def load_config(path: Optional[str] = None) -> MailConfig:
    path = path or config_path_from_env()
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"找不到配置文件：{path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件不是合法 JSON：{path}: {exc}") from exc
    return MailConfig.from_dict(raw)


@dataclass(frozen=True)
class RosterEntry:
    email: str
    name: str
    student_id: str
    username: str = ""
    actions: Tuple[str, ...] = ("faq",)
    enabled: bool = True


@dataclass(frozen=True)
class FaqEntry:
    id: str
    answer: str
    all_of: Tuple[str, ...] = ()
    any_of: Tuple[str, ...] = ()
    none_of: Tuple[str, ...] = ()
    enabled: bool = True


@dataclass
class Policy:
    roster: Dict[str, RosterEntry] = field(default_factory=dict)
    faq: Tuple[FaqEntry, ...] = ()

    def get_faq(self, faq_id: str) -> Optional[FaqEntry]:
        for entry in self.faq:
            if entry.id == faq_id:
                return entry
        return None


def _trigger_list(value: Any, name: str) -> Tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise ConfigError(f"{name} 必须是字符串数组")
    result: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(f"{name} 每项必须是非空字符串")
        if len(item) > 200 or len(result) >= 100:
            raise ConfigError(f"{name} 过长或条目过多")
        result.append(item.strip())
    return tuple(result)


def _parse_roster_entry(raw: Any, index: int) -> RosterEntry:
    if not isinstance(raw, dict):
        raise ConfigError(f"roster[{index}] 必须是对象")
    email = _as_email(raw.get("email"), f"roster[{index}].email")
    name = str(raw.get("name") or "").strip()
    if not NAME_RE.match(name):
        raise ConfigError(f"roster[{index}].name 无效")
    student_id = str(raw.get("student_id") or "").strip()
    if not STUDENT_ID_RE.match(student_id):
        raise ConfigError(f"roster[{index}].student_id 无效")
    username = str(raw.get("username") or "").strip()
    if username and not USERNAME_RE.match(username):
        raise ConfigError(f"roster[{index}].username 无效")
    actions_raw = raw.get("actions")
    if not isinstance(actions_raw, (list, tuple)) or not actions_raw:
        raise ConfigError(f"roster[{index}].actions 必须是非空数组")
    actions: List[str] = []
    for action in actions_raw:
        if not isinstance(action, str) or action not in ROSTER_ACTIONS:
            raise ConfigError(f"roster[{index}].actions 含不支持的动作：{action!r}")
        if action not in actions:
            actions.append(action)
    if "invite_new_device" in actions and not username:
        raise ConfigError(f"roster[{index}] 启用 invite_new_device 时必须填写 username")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError(f"roster[{index}].enabled 必须是 true/false")
    return RosterEntry(
        email=email,
        name=name,
        student_id=student_id,
        username=username,
        actions=tuple(actions),
        enabled=enabled,
    )


def _parse_faq_entry(raw: Any, index: int) -> FaqEntry:
    if not isinstance(raw, dict):
        raise ConfigError(f"faq[{index}] 必须是对象")
    faq_id = str(raw.get("id") or "").strip()
    if not FAQ_ID_RE.match(faq_id):
        raise ConfigError(f"faq[{index}].id 无效")
    answer = raw.get("answer")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 20000:
        raise ConfigError(f"faq[{index}].answer 必须是非空字符串（最多 20000 字符）")
    all_of = _trigger_list(raw.get("all_of"), f"faq[{index}].all_of")
    any_of = _trigger_list(raw.get("any_of"), f"faq[{index}].any_of")
    none_of = _trigger_list(raw.get("none_of"), f"faq[{index}].none_of")
    if not all_of and not any_of:
        raise ConfigError(f"faq[{index}] 至少需要 all_of 或 any_of 之一")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError(f"faq[{index}].enabled 必须是 true/false")
    return FaqEntry(
        id=faq_id,
        answer=answer.strip(),
        all_of=all_of,
        any_of=any_of,
        none_of=none_of,
        enabled=enabled,
    )


def policy_from_dict(data: Any) -> Policy:
    if not isinstance(data, dict):
        raise ConfigError("策略文件必须是 JSON 对象")
    roster_raw = data.get("roster", [])
    faq_raw = data.get("faq", [])
    if not isinstance(roster_raw, list):
        raise ConfigError("roster 必须是数组")
    if not isinstance(faq_raw, list):
        raise ConfigError("faq 必须是数组")
    roster: Dict[str, RosterEntry] = {}
    for index, item in enumerate(roster_raw):
        entry = _parse_roster_entry(item, index)
        if entry.email in roster:
            raise ConfigError(f"roster 中邮箱重复：{entry.email}")
        roster[entry.email] = entry
    faq: List[FaqEntry] = []
    seen_ids = set()
    for index, item in enumerate(faq_raw):
        entry = _parse_faq_entry(item, index)
        if entry.id in seen_ids:
            raise ConfigError(f"faq 中 id 重复：{entry.id}")
        seen_ids.add(entry.id)
        faq.append(entry)
    return Policy(roster=roster, faq=tuple(faq))


def load_policy(path: str) -> Policy:
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"找不到策略文件：{path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"策略文件不是合法 JSON：{path}: {exc}") from exc
    return policy_from_dict(raw)

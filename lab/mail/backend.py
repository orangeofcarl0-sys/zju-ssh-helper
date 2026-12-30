"""External command adapters for lab-mail (Agent Mail CLI and lab-enroll admin)."""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .config import MailConfig

MSG_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,179}$")
ATTACHMENT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


class BackendError(RuntimeError):
    def __init__(self, message: str, *, code: Optional[int] = None):
        super().__init__(message)
        self.code = code

    @property
    def auth_failed(self) -> bool:
        return self.code == 3

    @property
    def rate_limited(self) -> bool:
        return self.code == 7

    @property
    def retryable(self) -> bool:
        return self.code in (1, 4, None)


class EnrollAdminError(RuntimeError):
    pass


def _decode(data: Any) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return str(data)


def extract_json_object(text: str) -> Dict[str, Any]:
    value = str(text or "")
    start = value.find("{")
    if start < 0:
        raise ValueError("no JSON object in output")
    obj, _end = json.JSONDecoder().raw_decode(value[start:])
    if not isinstance(obj, dict):
        raise ValueError("JSON root is not an object")
    return obj


def _run_subprocess(
    argv: Sequence[str],
    *,
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: float = 60,
):
    return subprocess.run(
        list(argv),
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )


class AgentMailCLI:
    """Thin, validated wrapper over agently-cli.

    The Linux Agent Mail binary runs as the lab-mail service user and keeps
    OAuth credentials in a root-only config directory.
    """

    def __init__(self, cfg: MailConfig, runner: Optional[Callable[..., Any]] = None):
        self.cfg = cfg
        self._runner = runner or _run_subprocess

    def _env(self) -> Dict[str, str]:
        env = os.environ.copy()
        env["AGENTLY_CLI_CONFIG_DIR"] = self.cfg.cli_config_dir
        env["AGENTLY_CLI_NO_UPDATE_NOTIFIER"] = "1"
        env["HOME"] = self.cfg.cli_home
        env.setdefault("LANG", "C.UTF-8")
        return env

    def _run(self, args: Sequence[str], *, timeout: Optional[float] = None) -> Dict[str, Any]:
        if not os.path.isfile(self.cfg.cli_bin):
            raise BackendError(f"agently-cli 不存在：{self.cfg.cli_bin}")
        try:
            proc = self._runner(
                [self.cfg.cli_bin, *args],
                cwd=self.cfg.workdir,
                env=self._env(),
                timeout=float(timeout or self.cfg.cli_timeout_seconds),
            )
        except FileNotFoundError as exc:
            raise BackendError(f"无法执行 agently-cli：{exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise BackendError("agently-cli 执行超时", code=None) from exc
        except OSError as exc:
            raise BackendError(f"agently-cli 启动失败：{exc}") from exc

        stdout = _decode(getattr(proc, "stdout", b""))
        stderr = _decode(getattr(proc, "stderr", b""))
        code = int(getattr(proc, "returncode", 1))
        envelope: Optional[Dict[str, Any]] = None
        parse_error: Optional[str] = None
        try:
            envelope = extract_json_object(stdout)
        except (ValueError, json.JSONDecodeError) as exc:
            parse_error = str(exc)

        error_message = ""
        if envelope is not None:
            err = envelope.get("error")
            if isinstance(err, dict):
                error_message = str(err.get("message") or err.get("code") or "")
            elif err:
                error_message = str(err)
        if not error_message:
            error_message = (stderr.strip() or stdout.strip() or parse_error or "agently-cli 失败")[:400]

        if code == 3:
            raise BackendError(f"邮件授权失效：{error_message}", code=3)
        if code == 7:
            raise BackendError(f"邮件接口限流：{error_message}", code=7)
        if code != 0:
            raise BackendError(error_message, code=code)
        if envelope is None:
            raise BackendError(f"agently-cli 输出不是 JSON：{parse_error}", code=None)
        if envelope.get("ok") is not True:
            raise BackendError(error_message or "agently-cli 返回 ok=false", code=None)
        data = envelope.get("data")
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _validate_message_id(message_id: str) -> str:
        value = str(message_id or "")
        if not MSG_ID_RE.match(value):
            raise BackendError("非法邮件 ID")
        return value

    def refresh_auth(self) -> Dict[str, Any]:
        """Refresh the OAuth access token using the root-only refresh token."""
        return self._run(["auth", "refresh"], timeout=min(30, self.cfg.cli_timeout_seconds))

    def list_inbox(self, limit: int) -> List[Dict[str, Any]]:
        data = self._run(["message", "+list", "--dir", "inbox", "--limit", str(int(limit))])
        rows = data.get("data")
        if not isinstance(rows, list):
            return []
        return [row for row in rows if isinstance(row, dict)]

    def read_message(self, message_id: str) -> Dict[str, Any]:
        mid = self._validate_message_id(message_id)
        data = self._run(["message", "+read", "--id", mid])
        return data

    def send_reply(
        self,
        message_id: str,
        body: str,
        *,
        attachments: Optional[Sequence[Tuple[str, bytes]]] = None,
    ) -> Dict[str, Any]:
        mid = self._validate_message_id(message_id)
        raw = str(body or "")
        if not raw.strip():
            raise BackendError("回信正文为空")
        encoded = raw.encode("utf-8")
        if len(encoded) > 1024 * 1024:
            raise BackendError("回信正文超过 1MB 限制")
        os.makedirs(self.cfg.workdir, exist_ok=True)
        token = secrets.token_hex(8)
        created: List[str] = []
        body_name = f"reply-{token}.txt"
        attachment_args: List[str] = []
        try:
            body_path = os.path.join(self.cfg.workdir, body_name)
            with open(body_path, "wb") as handle:
                handle.write(encoded)
            try:
                os.chmod(body_path, 0o600)
            except OSError:
                pass
            created.append(body_path)
            for filename, content in attachments or []:
                if not ATTACHMENT_NAME_RE.match(filename):
                    raise BackendError(f"非法附件名：{filename!r}")
                payload = bytes(content)
                if len(payload) > 20 * 1024 * 1024:
                    raise BackendError(f"附件过大：{filename}")
                name = f"att-{token}-{filename}"
                path = os.path.join(self.cfg.workdir, name)
                with open(path, "wb") as handle:
                    handle.write(payload)
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
                created.append(path)
                attachment_args.extend(["--attachment", f"./{name}"])
            args = [
                "message",
                "+reply",
                "--id",
                mid,
                "--body-file",
                f"./{body_name}",
                "--body-format",
                "plain",
                "--confirmed",
                *attachment_args,
            ]
            return self._run(args)
        finally:
            for path in created:
                try:
                    os.unlink(path)
                except OSError:
                    pass


class EnrollAdminCLI:
    """Validated wrapper over lab-enroll-admin (single provisioning path)."""

    def __init__(self, cfg: MailConfig, runner: Optional[Callable[..., Any]] = None):
        self.cfg = cfg
        self._runner = runner or _run_subprocess

    def _run(self, args: Sequence[str], *, timeout: float = 30) -> Dict[str, Any]:
        if not os.path.isfile(self.cfg.lab_enroll_admin):
            raise EnrollAdminError(f"lab-enroll-admin 不存在：{self.cfg.lab_enroll_admin}")
        try:
            proc = self._runner(
                [self.cfg.lab_enroll_admin, *args],
                cwd=None,
                env=os.environ.copy(),
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise EnrollAdminError("lab-enroll-admin 执行超时") from exc
        except OSError as exc:
            raise EnrollAdminError(f"lab-enroll-admin 启动失败：{exc}") from exc
        stdout = _decode(getattr(proc, "stdout", b""))
        stderr = _decode(getattr(proc, "stderr", b""))
        code = int(getattr(proc, "returncode", 1))
        if code != 0:
            message = (stderr.strip() or stdout.strip() or f"exit {code}")[:400]
            raise EnrollAdminError(message)
        try:
            return extract_json_object(stdout)
        except (ValueError, json.JSONDecodeError) as exc:
            raise EnrollAdminError(f"lab-enroll-admin 输出不是 JSON：{exc}") from exc

    def create_invite(
        self, *, name: str, student_id: str, user: str, ttl_hours: int, note: str = "mail"
    ) -> Dict[str, Any]:
        data = self._run(
            [
                "invite",
                "--name",
                str(name),
                "--student-id",
                str(student_id),
                "--user",
                str(user),
                "--note",
                str(note),
                "--ttl-hours",
                str(int(ttl_hours)),
                "--json",
                "--config",
                self.cfg.lab_enroll_config,
            ]
        )
        for key in ("id", "code", "user", "name", "student_id", "expires_at"):
            if key not in data:
                raise EnrollAdminError(f"lab-enroll-admin 邀请结果缺少字段：{key}")
        return data

    def list_state(self) -> Dict[str, Any]:
        data = self._run(["list", "--json", "--config", self.cfg.lab_enroll_config])
        invites = data.get("invites")
        return {"invites": invites if isinstance(invites, list) else []}

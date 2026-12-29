"""HTTPS enrollment service for lab-enroll."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import ssl
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Deque, Dict, Optional, Tuple
from collections import deque

from .config import Config
from .keys import (
    PubKeyError,
    file_sha256,
    known_hosts_entry,
    parse_host_key,
    parse_pubkey,
)
from .provision import ProvisionError, Provisioner
from .store import Audit, Store, StoreError, utcnow

LOG = logging.getLogger("lab-enroll")

_NAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
_STUDENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_DEVICE_RE = re.compile(r"^[^\x00-\x1f\x7f]{1,64}$")
_CODE_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class EnrollError(Exception):
    def __init__(self, status: int, message: str, reason: str = ""):
        super().__init__(message)
        self.status = status
        self.message = message
        self.reason = reason


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float = 60.0, *, clock: Callable[[], float] = time.monotonic):
        self.limit = max(1, int(limit))
        self.window = float(window_seconds)
        self._clock = clock
        self._failures: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> Deque[float]:
        bucket = self._failures.setdefault(key, deque())
        cutoff = now - self.window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return bucket

    def blocked(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            bucket = self._prune(key, now)
            return len(bucket) >= self.limit

    def fail(self, key: str) -> None:
        now = self._clock()
        with self._lock:
            bucket = self._prune(key, now)
            bucket.append(now)


def load_package(path: str) -> Dict[str, Any]:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"组内安装包不存在：{path}")
    size = os.path.getsize(path)
    if size <= 0:
        raise ValueError(f"组内安装包为空：{path}")
    return {
        "path": path,
        "name": os.path.basename(path),
        "sha256": file_sha256(path),
        "size": size,
    }


class EnrollApp:
    def __init__(
        self,
        cfg: Config,
        store: Store,
        provisioner: Provisioner,
        *,
        package: Optional[Dict[str, Any]] = None,
        audit: Optional[Audit] = None,
        limiter: Optional[RateLimiter] = None,
        clock: Callable[[], Any] = utcnow,
    ):
        self.cfg = cfg
        self.store = store
        self.provisioner = provisioner
        self.package = package or load_package(cfg.package_path)
        self.audit = audit or Audit(cfg.audit_path)
        self.limiter = limiter or RateLimiter(cfg.max_failed_per_minute)
        self._clock = clock
        self._enroll_lock = threading.Lock()
        self.host_key = parse_host_key(cfg.host_public_key_path)
        self.host_known_hosts = known_hosts_entry(
            cfg.lab_host, cfg.ssh_port, self.host_key["type"], self.host_key["blob"]
        )

    # -- helpers -------------------------------------------------------------

    def _deny(self, ip: str, status: int, message: str, reason: str, **extra: Any) -> Tuple[int, Dict[str, Any]]:
        self.limiter.fail(ip)
        self.audit.write("enroll.denied", ip=ip, reason=reason, **extra)
        return status, {"ok": False, "error": message}

    @staticmethod
    def _text_field(payload: Dict[str, Any], key: str, pattern: re.Pattern, label: str, max_len: int = 256) -> str:
        value = payload.get(key)
        if not isinstance(value, str):
            raise EnrollError(400, f"{label} 必须填写", "bad_field")
        value = value.strip()
        if not value or len(value) > max_len or not pattern.match(value):
            raise EnrollError(400, f"{label} 格式无效", "bad_field")
        return value

    # -- public operations ---------------------------------------------------

    def enroll(self, payload: Any, client_ip: str) -> Tuple[int, Dict[str, Any]]:
        ip = str(client_ip or "unknown")
        if self.limiter.blocked(ip):
            return 429, {"ok": False, "error": "尝试过于频繁，请稍后再试"}
        if not isinstance(payload, dict):
            return self._deny(ip, 400, "请求格式无效", "bad_json")

        try:
            code = payload.get("code")
            if not isinstance(code, str) or not _CODE_RE.match(code.strip()):
                raise EnrollError(400, "邀请码格式无效", "bad_code_format")
            name = self._text_field(payload, "name", _NAME_RE, "姓名")
            student_id = self._text_field(payload, "student_id", _STUDENT_ID_RE, "学号/工号", max_len=32)
            device = self._text_field(payload, "device", _DEVICE_RE, "设备名")
            pubkey_raw = payload.get("pubkey")
            if not isinstance(pubkey_raw, str):
                raise EnrollError(400, "公钥必须填写", "bad_pubkey")
        except EnrollError as exc:
            return self._deny(ip, exc.status, exc.message, exc.reason)

        invite = self.store.get_invite_by_code(code)
        if not invite or self.store.invite_status(invite) != "active":
            return self._deny(ip, 403, "邀请码无效、已过期或已使用", "invite_invalid")
        if name != invite["name"] or student_id != invite["student_id"]:
            return self._deny(ip, 403, "邀请信息与登记信息不匹配", "invite_mismatch", invite_id=invite["id"])

        try:
            pubkey = parse_pubkey(pubkey_raw, fallback_comment=f"{invite['user']}@{device}")
        except PubKeyError as exc:
            return self._deny(ip, 400, f"公钥无效：{exc}", "bad_pubkey", invite_id=invite["id"])

        duplicate = self.store.find_duplicate_fingerprint(pubkey["fingerprint"], exclude_user=invite["user"])
        if duplicate:
            return self._deny(ip, 409, "该公钥已登记到其他成员账户", "duplicate_key", invite_id=invite["id"])

        with self._enroll_lock:
            # Re-check inside the lock in case another request consumed the invite.
            fresh = self.store.get_invite(invite["id"])
            if not fresh or self.store.invite_status(fresh) != "active":
                return self._deny(ip, 403, "邀请码无效、已过期或已使用", "invite_invalid", invite_id=invite["id"])
            try:
                result = self.provisioner.provision(fresh, pubkey)
            except ProvisionError as exc:
                return self._deny(
                    ip, 409, str(exc), "provision_failed", invite_id=fresh["id"], user=fresh["user"]
                )
            if not self.store.consume_invite(fresh["id"]):
                return self._deny(ip, 409, "邀请码已被使用", "invite_consumed", invite_id=fresh["id"])
            try:
                enrollment = self.store.add_enrollment(
                    invite_id=fresh["id"],
                    user=result["user"],
                    name=name,
                    student_id=student_id,
                    device=device,
                    fingerprint=pubkey["fingerprint"],
                    pubkey=pubkey["line"],
                )
                token, token_expires = self.store.create_package_token(
                    enrollment["id"], self.cfg.package_token_ttl_minutes
                )
            except StoreError as exc:
                LOG.exception("failed to persist enrollment")
                return 500, {"ok": False, "error": f"登记记录失败：{exc}"}

        self.audit.write(
            "enroll.success",
            ip=ip,
            invite_id=fresh["id"],
            enrollment_id=enrollment["id"],
            user=result["user"],
            fingerprint=pubkey["fingerprint"],
            device=device,
            created_account=result["created_account"],
        )
        response = {
            "ok": True,
            "user": result["user"],
            "uid": result["uid"],
            "fingerprint": pubkey["fingerprint"],
            "key_comment": pubkey["comment"],
            "key_already_present": result["key_already_present"],
            "created_account": result["created_account"],
            "workspace_windows": result["workspace_windows"],
            "workspace_linux": result["workspace_linux"],
            "host": self.cfg.lab_host,
            "port": self.cfg.ssh_port,
            "host_fingerprint": self.host_key["fingerprint"],
            "host_known_hosts": self.host_known_hosts,
            "package": {
                "name": self.package["name"],
                "sha256": self.package["sha256"],
                "size": self.package["size"],
                "download_path": f"/api/package/{token}",
                "expires_at": token_expires,
            },
            "enrolled_at": enrollment["created_at"],
        }
        return 200, response

    def take_package(self, token: str) -> Tuple[int, Any]:
        entry = self.store.consume_package_token(token)
        if entry is None:
            return 404, {"ok": False, "error": "下载链接无效或已过期"}
        try:
            with open(self.package["path"], "rb") as handle:
                data = handle.read()
        except OSError as exc:
            LOG.exception("package read failed")
            return 500, {"ok": False, "error": f"读取安装包失败：{exc}"}
        if hashlib.sha256(data).hexdigest() != self.package["sha256"]:
            LOG.error("package checksum changed on disk")
            return 500, {"ok": False, "error": "安装包校验值变化，请联系管理员"}
        self.audit.write("package.downloaded", enrollment_id=entry["enrollment_id"], name=self.package["name"])
        return 200, data


class _ThreadingServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class EnrollHandler(BaseHTTPRequestHandler):
    server_version = "lab-enroll/0.1"
    protocol_version = "HTTP/1.1"
    timeout = 20

    def log_message(self, fmt, *args):  # noqa: A003 - stdlib hook
        LOG.info("%s %s", self.address_string(), fmt % args)

    @property
    def app(self) -> EnrollApp:
        return self.server.app  # type: ignore[attr-defined]

    def _send(self, status: int, body: bytes, content_type: str, extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, obj: Any) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def do_POST(self):  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        if url.path != "/api/enroll":
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid Content-Length"})
            return
        if length <= 0 or length > self.app.cfg.max_body_bytes:
            self._send_json(413, {"ok": False, "error": "请求体过大或为空"})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        try:
            status, obj = self.app.enroll(payload, self.client_address[0])
        except Exception:
            LOG.exception("unhandled error in /api/enroll")
            status, obj = 500, {"ok": False, "error": "内部错误"}
        self._send_json(status, obj)

    def do_GET(self):  # noqa: N802
        url = urllib.parse.urlsplit(self.path)
        prefix = "/api/package/"
        if not url.path.startswith(prefix):
            self._send_json(404, {"ok": False, "error": "not found"})
            return
        token = urllib.parse.unquote(url.path[len(prefix) :])
        try:
            status, result = self.app.take_package(token)
        except Exception:
            LOG.exception("unhandled error in /api/package")
            status, result = 500, {"ok": False, "error": "内部错误"}
        if status != 200:
            self._send_json(status, result)
            return
        headers = {
            "Content-Disposition": f'attachment; filename="{self.app.package["name"]}"',
            "X-Checksum-SHA256": self.app.package["sha256"],
        }
        self._send(200, result, "application/zip", headers)


def make_tls_context(cfg: Config) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=cfg.tls_cert, keyfile=cfg.tls_key)
    return context


def build_server(
    cfg: Config,
    app: EnrollApp,
    *,
    bind: Optional[str] = None,
    port: Optional[int] = None,
    ssl_context: Optional[ssl.SSLContext] = None,
) -> _ThreadingServer:
    httpd = _ThreadingServer((bind if bind is not None else cfg.bind, cfg.port if port is None else port), EnrollHandler)
    httpd.app = app  # type: ignore[attr-defined]
    if ssl_context is not None:
        httpd.socket = ssl_context.wrap_socket(httpd.socket, server_side=True)
    return httpd


def serve(cfg: Config) -> None:
    if not os.path.isfile(cfg.tls_cert) or not os.path.isfile(cfg.tls_key):
        raise FileNotFoundError(f"TLS 证书/私钥缺失：{cfg.tls_cert} / {cfg.tls_key}")
    store = Store(cfg.db_path)
    app = EnrollApp(cfg, store, Provisioner(cfg))
    context = make_tls_context(cfg)
    httpd = build_server(cfg, app, ssl_context=context)
    LOG.info(
        "lab-enroll listening on https://%s:%s (package=%s sha256=%s)",
        cfg.bind,
        cfg.port,
        app.package["name"],
        app.package["sha256"],
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        store.close()

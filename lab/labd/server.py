"""Unix-socket JSON-RPC server.

Line-delimited JSON-RPC 2.0.  One thread per connection; executor
`next` long-polls are allowed to block that thread for up to 30s.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import socketserver
from typing import Any, Dict, Optional

from . import auth
from .rpc import RPC, RPCError

log = logging.getLogger("labd.server")

METHODS: Dict[str, str] = {
    "hello": "hello",
    "status": "status",
    "assess": "assess",
    "submit": "submit",
    "job.list": "job_list",
    "job.get": "job_get",
    "job.logs": "job_logs",
    "job.cancel": "job_cancel",
    "job.wait": "job_wait",
    "usage": "usage",
    "events.poll": "events_poll",
    "approval.list": "approvals_list",
    "approval.decide": "approvals_decide",
    "executor.hello": "executor_hello",
    "executor.heartbeat": "executor_heartbeat",
    "executor.next": "executor_next",
    "executor.started": "executor_started",
    "executor.output": "executor_output",
    "executor.finished": "executor_finished",
    "executor.reconcile": "executor_reconcile",
    "admin.scan_usage": "admin_scan_usage",
    "admin.requeue": "admin_requeue",
    "admin.audit_verify": "admin_audit_verify",
    "recover.action": "recover_action",
}


class ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(120.0)
        try:
            uid = auth.peer_uid(self.request)
        except OSError:
            return
        rpc: RPC = self.server.rpc  # type: ignore[attr-defined]
        while True:
            try:
                line = self.rfile.readline(1024 * 1024 + 1)
            except (socket.timeout, OSError):
                return
            if not line:
                return
            if len(line) > 1024 * 1024:
                self._write_error(None, -32600, "请求过大")
                return
            try:
                req = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._write_error(None, -32600, "无效 JSON")
                continue
            if not isinstance(req, dict):
                self._write_error(None, -32600, "请求必须是对象")
                continue
            req_id = req.get("id")
            method = req.get("method")
            params = req.get("params") or {}
            if not isinstance(method, str) or not isinstance(params, dict):
                self._write_error(req_id, -32600, "缺少 method 或 params 不是对象")
                continue
            name = METHODS.get(method)
            if not name:
                self._write_error(req_id, -32601, f"未知方法：{method}")
                continue
            try:
                result = getattr(rpc, name)(uid, params)
                if req_id is not None:
                    self._write({"jsonrpc": "2.0", "id": req_id, "result": result})
            except RPCError as exc:
                self._write_error(req_id, exc.code, exc.message, exc.data)
            except PermissionError as exc:
                self._write_error(req_id, -32001, str(exc))
            except Exception as exc:  # noqa: BLE001 - keep the daemon alive
                log.exception("method %s failed", method)
                self._write_error(req_id, -32603, f"内部错误：{exc}")

    def _write(self, obj: Dict[str, Any]) -> None:
        try:
            data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
            self.wfile.write(data)
            self.wfile.flush()
        except OSError:
            pass

    def _write_error(self, req_id: Any, code: int, message: str, data: Any = None) -> None:
        err: Dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        self._write({"jsonrpc": "2.0", "id": req_id, "error": err})


def make_server(socket_path: str, rpc: RPC) -> ThreadingUnixServer:
    parent = os.path.dirname(socket_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    try:
        os.unlink(socket_path)
    except FileNotFoundError:
        pass
    srv = ThreadingUnixServer(socket_path, Handler)
    srv.rpc = rpc  # type: ignore[attr-defined]
    os.chmod(socket_path, 0o666)
    log.info("listening on %s", socket_path)
    return srv

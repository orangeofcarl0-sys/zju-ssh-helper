"""JSON-RPC method implementation."""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from . import __version__, audit, auth, policy, usage as usage_mod
from .config import Config
from .db import Database, job_to_dict, utcnow
from .events import EventBus
from .executor import ExecutorRegistry, TERMINAL
from .scheduler import Scheduler

log = logging.getLogger("labd.rpc")


class RPCError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _job_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]


class RPC:
    def __init__(
        self,
        db: Database,
        config: Config,
        events: EventBus,
        registry: ExecutorRegistry,
        scheduler: Scheduler,
    ):
        self.db = db
        self.config = config
        self.events = events
        self.registry = registry
        self.scheduler = scheduler

    # ---------- helpers ----------
    def _user(self, uid: int) -> dict:
        user = auth.get_user(self.db, uid)
        if not user:
            auth.sync_users(
                self.db,
                self.config.admin_uid,
                self.config.executor_name,
                self.config.operator_users,
            )
            user = auth.get_user(self.db, uid)
        if not user:
            raise RPCError(-32001, f"未知 uid {uid}")
        return user

    def _require_job(self, uid: int, job_id: str, allow_operator: bool = False) -> tuple[dict, dict]:
        user = self._user(uid)
        row = self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if not row:
            raise RPCError(-32002, f"作业不存在：{job_id}")
        job = job_to_dict(row)
        roles = {"admin"} | ({"operator"} if allow_operator else set())
        if user["role"] not in roles and int(job["uid"]) != uid:
            raise RPCError(-32001, "无权访问他人的作业")
        return user, job

    def _ensure_log_dir(self) -> None:
        os.makedirs(os.path.join(self.config.log_dir, "jobs"), exist_ok=True)

    # ---------- basic ----------
    def hello(self, uid: int, params: dict) -> dict:
        user = self._user(uid)
        return {
            "ok": True,
            "uid": uid,
            "user": user,
            "server": "labd",
            "version": __version__,
            "capabilities": ["jobs", "events", "usage", "executor"],
        }

    def status(self, uid: int, params: dict) -> dict:
        self._user(uid)
        states = {
            r["state"]: int(r["c"])
            for r in self.db.query("SELECT state, COUNT(*) c FROM jobs GROUP BY state")
        }
        workers = []
        for w in self.registry.workers.values():
            workers.append(
                {
                    "id": w.id,
                    "host": w.host,
                    "capacity": w.capacity,
                    "used_cpu": w.used_cpu,
                    "used_gpu": w.used_gpu,
                    "current": w.current,
                    "queue": len(w.queue),
                    "last_heartbeat": datetime.fromtimestamp(w.last_heartbeat).isoformat(timespec="seconds"),
                }
            )
        try:
            du = shutil.disk_usage(self.config.lab_root)
            disk = {
                "total_gb": round(du.total / 1e9, 1),
                "used_gb": round(du.used / 1e9, 1),
                "free_gb": round(du.free / 1e9, 1),
                "percent": round(du.used * 100.0 / du.total, 1),
            }
        except OSError:
            disk = {}
        return {
            "states": states,
            "workers": workers,
            "capacity": self.config.capacity,
            # Public configuration, not a secret: lab-mcp's `lab_exec` needs it
            # to build `python -c ...` without keeping a second copy that drifts.
            "python_base": self.config.python.get("base", ""),
            "disk": disk,
            "queue": states.get("queued", 0),
            "running": states.get("running", 0) + states.get("admitted", 0),
        }

    def assess(self, uid: int, params: dict) -> dict:
        self._user(uid)
        cls = str(params.get("class", "cpu"))
        est = int(params.get("est_sec") or 1800)
        rows = self.db.query(
            "SELECT class, est_sec FROM jobs WHERE state IN ('queued','admitted','running')"
        )
        ahead = 0
        for r in rows:
            if cls == "gpu" and r["class"] != "gpu":
                continue
            ahead += int(r["est_sec"] or 1800)
        return {
            "queue": {
                "queued": len([r for r in rows if r["class"] == cls]),
                "ahead_est_sec": ahead,
            },
            "eta_p50_sec": ahead + est if ahead else 0,
            "capacity": self.config.capacity,
        }

    # ---------- jobs ----------
    def submit(self, uid: int, params: dict) -> dict:
        user = self._user(uid)
        decision = policy.validate_submit(user, params, self.config)
        if not decision.allow:
            audit.append(self.db, uid, "job.submit", "", "deny", "rejected", decision.as_dict())
            raise RPCError(-32001, "策略拒绝：" + "; ".join(decision.reasons))
        if decision.decision == "ask":
            audit.append(self.db, uid, "job.submit", "", "ask", "pending", decision.as_dict())
            return {"state": "needs_approval", "reasons": decision.reasons}

        norm = decision.normalized
        idem = params.get("idempotency_key")
        if idem:
            row = self.db.one(
                "SELECT * FROM jobs WHERE idempotency_key=? AND state NOT IN "
                "('done','failed','timeout','canceled','lost','oom')",
                (str(idem),),
            )
            if row:
                return {"job_id": row["id"], "state": row["state"], "idempotent": True}

        job_id = _job_id()
        env = params.get("env") or {}
        if not isinstance(env, dict):
            raise RPCError(-32602, "env 必须是对象")
        env = {str(k): str(v) for k, v in env.items()}
        resources = norm["resources"]
        est = params.get("est_sec")
        try:
            est = int(est) if est is not None else None
        except (TypeError, ValueError):
            est = None
        cls = norm["class"]
        from .scheduler import estimate_sec

        est = est or estimate_sec({"class": cls})
        log_path = os.path.join(self.config.log_dir, "jobs", job_id + ".log")
        self._ensure_log_dir()
        open(log_path, "a", encoding="utf-8").close()

        self.db.execute(
            """INSERT INTO jobs(id, project_id, uid, class, kind, argv_json, cwd,
                                env_json, resources_json, state, priority,
                                idempotency_key, submitted_at, est_sec,
                                timeout_sec, log_path, origin, request_id,
                                requested_by, snapshot_json)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id,
                params.get("project_id"),
                uid,
                cls,
                norm["kind"],
                json.dumps(norm["argv"], ensure_ascii=False),
                norm["cwd"],
                json.dumps(env, ensure_ascii=False),
                json.dumps(resources, ensure_ascii=False),
                "queued",
                max(0, min(100, int(params.get("priority") or 0))),
                str(idem) if idem else None,
                utcnow(),
                est,
                norm.get("timeout_sec"),
                log_path,
                norm.get("origin") or "",
                norm.get("request_id") or "",
                norm.get("requested_by") or "",
                json.dumps(norm.get("snapshot"), ensure_ascii=False) if norm.get("snapshot") else None,
            ),
        )
        audit.append(
            self.db,
            uid,
            "job.submit",
            job_id,
            decision.decision,
            "queued",
            {
                "kind": norm["kind"],
                "argv": norm["argv"],
                "cwd": norm["cwd"],
                "resources": resources,
                "origin": norm.get("origin") or "",
                "request_id": norm.get("request_id") or "",
                "requested_by": norm.get("requested_by") or "",
                "snapshot": norm.get("snapshot"),
            },
        )
        self.events.emit(uid, "job.queued", {"job_id": job_id, "kind": norm["kind"]}, job_id)
        self.scheduler.wake()
        queue_pos = self.db.one(
            "SELECT COUNT(*) c FROM jobs WHERE state='queued' AND submitted_at < "
            "(SELECT submitted_at FROM jobs WHERE id=?)",
            (job_id,),
        )["c"]
        return {
            "job_id": job_id,
            "state": "queued",
            "warnings": decision.reasons,
            "queue_position": int(queue_pos) + 1,
            "eta_seconds": self.scheduler.eta_seconds(job_id),
        }

    def job_list(self, uid: int, params: dict) -> dict:
        user = self._user(uid)
        where = []
        args: list[Any] = []
        if user["role"] not in ("admin", "operator") or params.get("mine", False):
            where.append("uid=?")
            args.append(uid)
        state = params.get("state")
        if state:
            where.append("state=?")
            args.append(str(state))
        sql = "SELECT * FROM jobs"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY submitted_at DESC LIMIT ?"
        args.append(min(500, int(params.get("limit", 50))))
        rows = [job_to_dict(r) for r in self.db.query(sql, args)]
        return {"jobs": rows}

    def job_get(self, uid: int, params: dict) -> dict:
        _, job = self._require_job(uid, str(params.get("job_id", "")), allow_operator=True)
        job["eta_seconds"] = self.scheduler.eta_seconds(job["id"])
        return {"job": job}

    def job_logs(self, uid: int, params: dict) -> dict:
        _, job = self._require_job(uid, str(params.get("job_id", "")), allow_operator=True)
        path = job.get("log_path")
        tail = int(params.get("tail", 200))
        lines: list[str] = []
        if path and os.path.exists(path):
            size = os.path.getsize(path)
            with open(path, "rb") as f:
                if size > 512 * 1024:
                    f.seek(-512 * 1024, os.SEEK_END)
                data = f.read().decode("utf-8", "replace")
            lines = data.splitlines()[-max(1, tail):]
        return {"job_id": job["id"], "lines": lines, "truncated": bool(path and os.path.getsize(path) > 512 * 1024)}

    def job_cancel(self, uid: int, params: dict) -> dict:
        user, job = self._require_job(uid, str(params.get("job_id", "")))
        result = self.scheduler.cancel(job["id"])
        audit.append(self.db, uid, "job.cancel", job["id"], "allow", result, {})
        return {"job_id": job["id"], "result": result}

    def job_wait(self, uid: int, params: dict) -> dict:
        job_id = str(params.get("job_id", ""))
        timeout = min(600.0, float(params.get("timeout", 60)))
        deadline = time.time() + max(0.0, timeout)
        while True:
            _, job = self._require_job(uid, job_id, allow_operator=True)
            if job["state"] in TERMINAL:
                return {"job": job}
            if time.time() >= deadline:
                return {"job": job, "timeout": True}
            time.sleep(1.0)

    # ---------- usage / events ----------
    def usage(self, uid: int, params: dict) -> dict:
        self._user(uid)
        # `scan=true` means "refresh now"; it used to be ignored whenever any cached
        # row existed, so the numbers a member saw could be arbitrarily stale.
        if params.get("scan", False):
            rows = usage_mod.scan_all(self.db, self.config)
        else:
            rows = usage_mod.latest(self.db)
        # `members` must cover every account, not only those with a scanned directory;
        # otherwise a new member shows up as an empty list (the old `members: []`).
        users = {r["name"]: int(r["uid"]) for r in self.db.query("SELECT uid, name FROM users")}
        entries: Dict[str, dict] = {}
        for r in rows:
            name = str(r["project_id"])
            entries[name] = {
                "name": name,
                "uid": int(r["uid"]),
                "bytes": int(r["bytes"]),
                "ts": r["ts"],
            }
        for name, member_uid in users.items():
            entries.setdefault(name, {"name": name, "uid": member_uid, "bytes": 0, "ts": None})
        total = shutil.disk_usage(self.config.lab_root) if os.path.isdir(self.config.lab_root) else None
        return {
            "members": sorted(entries.values(), key=lambda x: x["bytes"], reverse=True),
            "disk": (
                {
                    "total_gb": round(total.total / 1e9, 1),
                    "used_gb": round(total.used / 1e9, 1),
                    "free_gb": round(total.free / 1e9, 1),
                    "percent": round(total.used * 100.0 / total.total, 1),
                }
                if total
                else {}
            ),
        }

    def events_poll(self, uid: int, params: dict) -> dict:
        self._user(uid)
        since = int(params.get("since", 0))
        timeout = min(60.0, float(params.get("timeout", 30)))
        events = self.events.poll(uid, since=since, timeout=timeout)
        return {"events": events, "last_seq": events[-1]["seq"] if events else since}

    def approvals_list(self, uid: int, params: dict) -> dict:
        rows = self.db.query(
            "SELECT * FROM approvals WHERE uid=? AND state='pending' ORDER BY requested_at",
            (uid,),
        )
        return {"approvals": [dict(r) for r in rows]}

    def approvals_decide(self, uid: int, params: dict) -> dict:
        approval_id = str(params.get("id", ""))
        action = str(params.get("action", ""))
        if action not in ("accept", "decline"):
            raise RPCError(-32602, "action 必须是 accept/decline")
        row = self.db.one("SELECT * FROM approvals WHERE id=?", (approval_id,))
        if not row:
            raise RPCError(-32002, "审批不存在")
        if int(row["uid"]) != uid:
            raise RPCError(-32001, "无权处理该审批")
        state = "accepted" if action == "accept" else "declined"
        self.db.execute(
            "UPDATE approvals SET state=?, decided_by=?, decided_at=? WHERE id=?",
            (state, uid, utcnow(), approval_id),
        )
        self.events.emit(uid, "approval.decided", {"id": approval_id, "state": state})
        return {"id": approval_id, "state": state}

    # ---------- executor ----------
    def executor_hello(self, uid: int, params: dict) -> dict:
        user = self._user(uid)
        if user["role"] != "executor" and user["role"] != "admin":
            raise RPCError(-32001, "只有 executor 账户可以注册")
        worker_id = str(params.get("worker_id", ""))
        if not worker_id:
            raise RPCError(-32602, "缺少 worker_id")
        w = self.registry.register(
            worker_id,
            str(params.get("host", "")),
            params.get("capacity") or {},
            str(params.get("version", "")),
        )
        audit.append(self.db, uid, "executor.hello", worker_id, "allow", "registered", w.capacity)
        return {
            "ok": True,
            "worker_id": worker_id,
            "session": w.session,
            "log_dir": os.path.join(self.config.log_dir, "jobs"),
            "heartbeat_sec": 5,
        }

    def executor_heartbeat(self, uid: int, params: dict) -> dict:
        self._executor_only(uid)
        return self.registry.heartbeat(str(params.get("worker_id", "")), params)

    def executor_next(self, uid: int, params: dict) -> dict:
        self._executor_only(uid)
        worker_id = str(params.get("worker_id", ""))
        timeout = min(60.0, float(params.get("timeout_sec", 30)))
        session = params.get("session")
        job = self.registry.next_job(worker_id, timeout=timeout, session=session)
        return {"job": job}

    def executor_started(self, uid: int, params: dict) -> dict:
        self._executor_only(uid)
        job_id = str(params.get("job_id", ""))
        worker_id = str(params.get("worker_id", ""))
        pid = params.get("pid")
        # Bind the transition to the worker that owns the job: without this any
        # executor-role caller could flip an arbitrary job to running.
        cur = self.db.execute(
            """UPDATE jobs SET state='running', started_at=?, pid=?
               WHERE id=? AND worker_id=? AND state IN ('admitted','running','lost')""",
            (utcnow(), int(pid) if pid is not None else None, job_id, worker_id),
        )
        if cur.rowcount == 0:
            return {"ok": False, "error": "not your job"}
        self.events.emit(None, "job.started", {"job_id": job_id, "pid": pid}, job_id)
        return {"ok": True}

    def executor_output(self, uid: int, params: dict) -> dict:
        self._executor_only(uid)
        job_id = str(params.get("job_id", ""))
        worker_id = str(params.get("worker_id", ""))
        chunk = str(params.get("chunk", ""))
        row = self.db.one(
            "SELECT log_path FROM jobs WHERE id=? AND worker_id=?", (job_id, worker_id)
        )
        if not row:
            return {"ok": False, "error": "not your job"}
        if not row["log_path"]:
            return {"ok": False, "error": "no log path"}
        path = row["log_path"]
        cap = 100 * 1024 * 1024
        try:
            if os.path.exists(path) and os.path.getsize(path) >= cap:
                return {"ok": False, "error": "log cap reached"}
            with open(path, "a", encoding="utf-8") as f:
                f.write(chunk)
            # Re-check after the append: a single chunk can cross the cap, and the
            # executor needs to learn it should stop sending.
            if os.path.getsize(path) >= cap:
                with open(path, "a", encoding="utf-8") as f:
                    f.write("\n[log truncated at 100MB]\n")
                return {"ok": False, "error": "log cap reached"}
        except OSError as exc:
            log.warning("append log failed: %s", exc)
            return {"ok": False, "error": "write failed"}
        return {"ok": True}

    def executor_finished(self, uid: int, params: dict) -> dict:
        self._executor_only(uid)
        worker_id = str(params.get("worker_id", ""))
        job_id = str(params.get("job_id", ""))
        state = str(params.get("state", "failed"))
        exit_code = params.get("exit_code")
        res = self.registry.finish(
            worker_id,
            job_id,
            state,
            int(exit_code) if exit_code is not None else None,
            str(params.get("error", "")),
            int(params["peak_rss_mb"]) if params.get("peak_rss_mb") is not None else None,
            int(params["gpu_sec"]) if params.get("gpu_sec") is not None else None,
        )
        if not res.get("ok"):
            return res
        row = self.db.one("SELECT uid, state FROM jobs WHERE id=?", (job_id,))
        target_uid = int(row["uid"]) if row else None
        # finish() keeps a canceled job canceled; report the state that was stored.
        stored = row["state"] if row else state
        event_type = "job.finished" if stored == "done" else "job.failed"
        self.events.emit(target_uid, event_type, {"job_id": job_id, "state": stored, "exit_code": exit_code}, job_id)
        audit.append(self.db, uid, "executor.finish", job_id, "allow", stored,
                     {"exit_code": exit_code})
        self.scheduler.wake()
        return {"ok": True}

    def executor_reconcile(self, uid: int, params: dict) -> dict:
        self._executor_only(uid)
        worker_id = str(params.get("worker_id", ""))
        result = self.registry.reconcile(worker_id, params.get("jobs") or [])
        for job_id in result["lost"]:
            self.events.emit(None, "job.lost", {"job_id": job_id}, job_id)
        return result

    def _executor_only(self, uid: int) -> dict:
        user = self._user(uid)
        if user["role"] not in ("executor", "admin"):
            raise RPCError(-32001, "executor 权限不足")
        return user

    # ---------- admin ----------
    def admin_scan_usage(self, uid: int, params: dict) -> dict:
        user = self._user(uid)
        if user["role"] != "admin":
            raise RPCError(-32001, "仅管理员")
        rows = usage_mod.scan_all(self.db, self.config, timeout=int(params.get("timeout", 60)))
        return {"members": rows}

    def admin_requeue(self, uid: int, params: dict) -> dict:
        user = self._user(uid)
        if user["role"] != "admin":
            raise RPCError(-32001, "仅管理员")
        ok = self.scheduler.requeue(str(params.get("job_id", "")))
        return {"ok": ok}

    def admin_audit_verify(self, uid: int, params: dict) -> dict:
        user = self._user(uid)
        if user["role"] != "admin":
            raise RPCError(-32001, "仅管理员")
        return audit.verify(self.db)

    def recover_action(self, uid: int, params: dict) -> dict:
        self._user(uid)
        action = str(params.get("action", ""))
        allowed = {"fix_perms", "restore_trash", "remount", "purge_my_scratch", "reset_token"}
        if action not in allowed:
            raise RPCError(-32602, f"不支持的自救动作：{action}")
        audit.append(self.db, uid, "recover", action, "allow", "not-implemented", params)
        return {"ok": False, "error": "P2 实现"}

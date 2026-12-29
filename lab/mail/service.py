"""Rule-based mail processor for lab-mail.

Only deterministic, whitelisted, low-risk actions are executed:
- onboarding invitations routed through the existing lab-enroll-admin CLI;
- static FAQ replies from the root-only policy.
Everything else is archived under pending/ for human / labops review.
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .backend import (
    BackendError,
    EnrollAdminError,
    MSG_ID_RE,
)
from .config import EMAIL_RE, FaqEntry, MailConfig, Policy, RosterEntry
from .state import (
    Audit,
    StateStore,
    iso,
    remove_pending,
    utcnow,
    write_pending,
)
from .template import (
    ParseError,
    extract_text,
    match_faq,
    parse_onboarding,
    parse_subject_action,
)

LOG = logging.getLogger("lab-mail")


def default_user_exists(username: str) -> bool:
    try:
        import pwd  # type: ignore
    except ImportError:
        return False
    try:
        pwd.getpwnam(username)
        return True
    except KeyError:
        return False


def _sender_of(message: Dict[str, Any]) -> Tuple[str, str]:
    raw = message.get("from")
    if isinstance(raw, dict):
        email = str(raw.get("email") or "").strip().lower()
        name = str(raw.get("name") or "").strip()
        return email, name
    if isinstance(raw, str):
        value = raw.strip()
        match = re.search(r"<([^<>]+)>", value)
        email = (match.group(1) if match else value).strip().lower()
        return email, ""
    return "", ""


def _norm_sender(email: str) -> str:
    return str(email or "").strip().lower()


def _short_error(exc: Exception, limit: int = 180) -> str:
    text = re.sub(r"\s+", " ", str(exc)).strip()
    return text[:limit]


class MailProcessor:
    def __init__(
        self,
        cfg: MailConfig,
        policy: Policy,
        store: StateStore,
        backend: Any,
        admin: Any,
        audit: Optional[Audit] = None,
        *,
        clock: Callable[[], datetime] = utcnow,
        user_exists: Callable[[str], bool] = default_user_exists,
    ):
        self.cfg = cfg
        self.policy = policy
        self.store = store
        self.backend = backend
        self.admin = admin
        self.audit = audit or Audit(cfg.audit_path)
        self._clock = clock
        self._user_exists = user_exists

    # -- helpers -------------------------------------------------------------

    def _now(self) -> datetime:
        return self._clock().astimezone(timezone.utc).replace(microsecond=0)

    def _now_iso(self) -> str:
        return iso(self._now())

    def _day_start_iso(self) -> str:
        now = self._now()
        return iso(now.replace(hour=0, minute=0, second=0, microsecond=0))

    def _is_own_or_automated(self, sender: str) -> bool:
        email = _norm_sender(sender)
        if not email:
            return False
        own = _norm_sender(self.cfg.mailbox)
        if own and email == own:
            return True
        local, _, domain = email.partition("@")
        if domain == "agent.qq.com" and email not in self.policy.roster:
            return True
        if local in {"noreply", "no-reply", "mailer-daemon", "postmaster", "donotreply", "do-not-reply"}:
            return True
        return False

    def _script_payload(self) -> Tuple[bytes, str]:
        try:
            with open(self.cfg.lab_enroll_script, "rb") as handle:
                data = handle.read()
        except OSError as exc:
            raise RuntimeError(f"无法读取 lab_enroll.py：{exc}") from exc
        if not data:
            raise RuntimeError("lab_enroll.py 为空")
        return data, hashlib.sha256(data).hexdigest()

    def _rate_limited(self, sender: str, action: str) -> Optional[str]:
        since = self._day_start_iso()
        if self.store.count_replies_since(since) >= self.cfg.max_auto_replies_per_day:
            return "rate_limited_global"
        if self.store.count_sender_replies_since(sender, since) >= self.cfg.max_replies_per_sender_per_day:
            return "rate_limited_sender"
        if action in ("invite_new", "invite_new_device"):
            if self.store.count_sender_invites_since(sender, since) >= self.cfg.max_invites_per_sender_per_day:
                return "rate_limited_invite"
        if action == "faq":
            if (
                self.store.count_sender_replies_since(sender, since, action="faq")
                >= self.cfg.max_faq_per_sender_per_day
            ):
                return "rate_limited_faq"
        return None

    def _active_invite_exists(self, username: str) -> Tuple[bool, Optional[str]]:
        try:
            state = self.admin.list_state()
        except EnrollAdminError as exc:
            return False, _short_error(exc)
        for item in state.get("invites", []):
            if not isinstance(item, dict):
                continue
            if str(item.get("user") or "") == username and str(item.get("status") or "") == "active":
                return True, None
        return False, None

    def _evaluate(self, sender: str, subject: str, text: str) -> Dict[str, Any]:
        entry = self.policy.roster.get(sender)
        if not entry or not entry.enabled:
            return {"kind": "pending", "reason": "sender_not_allowed", "action": ""}

        action = parse_subject_action(subject)
        if action:
            if action not in entry.actions:
                return {"kind": "pending", "reason": "action_not_allowed", "action": action}
            try:
                form = parse_onboarding(text)
            except ParseError as exc:
                return {
                    "kind": "pending",
                    "reason": f"template_invalid:{exc.reason}",
                    "action": action,
                }
            if form["name"] != entry.name or form["student_id"] != entry.student_id:
                return {"kind": "pending", "reason": "roster_mismatch", "action": action}
            username = form["username"]
            if entry.username and entry.username != username:
                return {"kind": "pending", "reason": "roster_mismatch", "action": action}
            if action == "invite_new":
                if self._user_exists(username):
                    return {"kind": "pending", "reason": "username_exists", "action": action}
            else:  # invite_new_device
                if not entry.username:
                    return {"kind": "pending", "reason": "roster_missing_username", "action": action}
                if not self._user_exists(username):
                    return {"kind": "pending", "reason": "account_missing", "action": action}
            has_active, admin_err = self._active_invite_exists(username)
            if admin_err is not None:
                return {"kind": "pending", "reason": "admin_state_error", "action": action}
            if has_active:
                return {"kind": "pending", "reason": "active_invite_exists", "action": action}
            limited = self._rate_limited(sender, action)
            if limited:
                return {"kind": "pending", "reason": limited, "action": action}
            return {
                "kind": "invite",
                "action": action,
                "reason": "",
                "entry": entry,
                "form": form,
            }

        if "faq" not in entry.actions:
            return {"kind": "pending", "reason": "no_rule_match", "action": ""}
        matches = match_faq(self.policy.faq, subject, text)
        if not matches:
            return {"kind": "pending", "reason": "no_rule_match", "action": "faq"}
        if len(matches) > 1:
            return {"kind": "pending", "reason": "faq_ambiguous", "action": "faq"}
        limited = self._rate_limited(sender, "faq")
        if limited:
            return {"kind": "pending", "reason": limited, "action": "faq"}
        return {"kind": "faq", "action": "faq", "reason": "", "faq": matches[0], "entry": entry}

    def _pending_payload(
        self,
        message_id: str,
        *,
        rfc_message_id: str = "",
        sender: str = "",
        sender_name: str = "",
        subject: str = "",
        received_at: str = "",
        text: str = "",
        action: str = "",
        reason: str = "",
        status: str = "pending",
        invite_id: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "message_id": message_id,
            "rfc_message_id": rfc_message_id,
            "from": {"email": sender, "name": sender_name},
            "subject": subject,
            "received_at": received_at,
            "text": text,
            "action": action,
            "reason": reason,
            "status": status,
            "created_at": self._now_iso(),
        }
        if invite_id is not None:
            payload["invite_id"] = invite_id
        if extra:
            payload.update(extra)
        return payload

    def _mark_pending(
        self,
        row: Dict[str, Any],
        reason: str,
        *,
        action: str = "",
        text: str = "",
        invite_id: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        message_id = row["message_id"]
        self.store.update_message(
            message_id, status="pending", reason=reason, action=action or row.get("action", "")
        )
        payload = self._pending_payload(
            message_id,
            rfc_message_id=row.get("rfc_message_id", ""),
            sender=row.get("sender", ""),
            sender_name=row.get("sender_name", ""),
            subject=row.get("subject", ""),
            received_at=row.get("received_at", ""),
            text=text,
            action=action or row.get("action", ""),
            reason=reason,
            status="pending",
            invite_id=invite_id if invite_id is not None else row.get("invite_id"),
            extra=extra,
        )
        write_pending(self.cfg, payload)
        self.audit.write(
            "mail.pending",
            message_id=message_id,
            action=action or row.get("action", ""),
            reason=reason,
        )

    # -- reply composition ---------------------------------------------------

    def _build_invite_reply(self, *, invite: Dict[str, Any], form: Dict[str, str], script: Optional[Tuple[bytes, str]]) -> str:
        server_url = str(invite.get("server_url") or "").strip()
        tls_fp = str(invite.get("tls_fingerprint") or "").strip()
        if not server_url or not tls_fp:
            raise RuntimeError("邀请结果缺少 server_url 或 tls_fingerprint")
        code = str(invite.get("code") or "")
        user = str(invite.get("user") or "")
        name = str(invite.get("name") or form["name"])
        student_id = str(invite.get("student_id") or form["student_id"])
        expires_at = str(invite.get("expires_at") or "")
        lines = [
            "您好：",
            "",
            "这是课题组工作站的 lab-enroll 一次性邀请（仅限本人使用，请勿转发）：",
            "",
            f"  姓名：{name}",
            f"  学号/工号：{student_id}",
            f"  用户名：{user}",
            f"  设备名：{form.get('device', '')}",
            f"  邀请码：{code}",
            f"  有效期至：{expires_at}",
            f"  登记地址：{server_url}",
            f"  TLS 证书指纹：{tls_fp}",
            "",
            "请在你自己的电脑（Windows 10/11 或 macOS/Linux，需 Python 3.9+ 与 OpenSSH）运行：",
            "",
            f"  python lab_enroll.py --server {server_url} --tls-fingerprint {tls_fp} \\",
            f"      --code {code} --name \"{name}\" --student-id {student_id}",
            "",
        ]
        lines.append("脚本获取地址：")
        lines.append(f"  {self.cfg.public_script_url}")
        if script is not None:
            _data, sha = script
            lines.append(f"  SHA256：{sha}")
        lines.append("")
        lines.extend(
            [
                "脚本会检查/生成本机 ~/.ssh/lab_ed25519，提交公钥并自动下载、校验、解压组内包。",
                "登记地址与 TLS 证书指纹已绑定在命令中；如指纹或地址不符，请不要继续。",
                "",
            ]
        )
        return "\n".join(lines)

    # -- sending -------------------------------------------------------------

    def _send_and_record(
        self,
        row: Dict[str, Any],
        *,
        action: str,
        body: str,
        attachments: Optional[List[Tuple[str, bytes]]] = None,
    ) -> bool:
        message_id = row["message_id"]
        attempts = int(row.get("reply_attempts") or 0) + 1
        try:
            self.backend.send_reply(message_id, body, attachments=attachments or [])
        except Exception as exc:  # noqa: BLE001 - every send failure becomes state
            reason = f"reply_failed:{_short_error(exc)}"
            if attempts >= self.cfg.max_reply_attempts:
                self.store.update_message(
                    message_id,
                    status="pending",
                    reason=reason,
                    reply_attempts=attempts,
                    reply_body="",
                    invite_code="",
                )
                payload = self._pending_payload(
                    message_id,
                    rfc_message_id=row.get("rfc_message_id", ""),
                    sender=row.get("sender", ""),
                    sender_name=row.get("sender_name", ""),
                    subject=row.get("subject", ""),
                    received_at=row.get("received_at", ""),
                    action=action,
                    reason=reason,
                    status="pending",
                    invite_id=row.get("invite_id"),
                    extra={"note": "invite created but reply could not be delivered; revoke invite_id if needed"},
                )
                write_pending(self.cfg, payload)
                self.audit.write(
                    "mail.reply_failed_final",
                    message_id=message_id,
                    action=action,
                    attempts=attempts,
                    invite_id=row.get("invite_id"),
                )
            else:
                self.store.update_message(
                    message_id,
                    status="reply_failed",
                    reason=reason,
                    reply_attempts=attempts,
                    action=action,
                    reply_body=body,
                )
                self.audit.write(
                    "mail.reply_failed",
                    message_id=message_id,
                    action=action,
                    attempts=attempts,
                    retryable=bool(getattr(exc, "retryable", False)),
                )
            return False
        self.store.update_message(
            message_id,
            status="done",
            reason="",
            action=action,
            reply_attempts=attempts,
            reply_sent_at=self._now_iso(),
            reply_body="",
            invite_code="",
        )
        remove_pending(self.cfg, message_id)
        self.audit.write(
            "mail.reply_sent",
            message_id=message_id,
            action=action,
            invite_id=row.get("invite_id"),
        )
        return True

    # -- main processing -----------------------------------------------------

    def _handle_read_message(self, data: Dict[str, Any]) -> None:
        message_id = str(data.get("message_id") or "")
        if not MSG_ID_RE.match(message_id):
            LOG.warning("skip message with invalid id")
            return
        if self.store.get_message(message_id):
            return
        rfc_message_id = str(data.get("rfc_message_id") or "")
        sender, sender_name = _sender_of(data)
        subject = str(data.get("subject") or "")
        received_at = str(data.get("created_at") or data.get("received_at") or "")
        text = extract_text(data, self.cfg.max_body_chars)

        if rfc_message_id:
            prior = self.store.find_by_rfc(rfc_message_id)
            if prior:
                inserted = self.store.insert_message(
                    message_id=message_id,
                    rfc_message_id=rfc_message_id,
                    sender=sender,
                    sender_name=sender_name,
                    subject=subject,
                    received_at=received_at,
                    status="ignored",
                    reason="duplicate_rfc",
                )
                if inserted:
                    self.audit.write("mail.ignored", message_id=message_id, reason="duplicate_rfc")
                return

        inserted = self.store.insert_message(
            message_id=message_id,
            rfc_message_id=rfc_message_id,
            sender=sender,
            sender_name=sender_name,
            subject=subject,
            received_at=received_at,
            status="new",
        )
        if not inserted:
            return
        self.audit.write("mail.received", message_id=message_id, sender=sender)
        row = self.store.get_message(message_id) or {}

        if not EMAIL_RE.match(sender):
            self._mark_pending(row, "invalid_sender", text=text)
            return
        if self._is_own_or_automated(sender):
            self.store.update_message(message_id, status="ignored", reason="automated_or_own_sender")
            self.audit.write("mail.ignored", message_id=message_id, reason="automated_or_own_sender")
            return

        decision = self._evaluate(sender, subject, text)
        if decision["kind"] == "pending":
            self._mark_pending(row, decision["reason"], action=decision.get("action", ""), text=text)
            return

        if self.cfg.mode != "active":
            action = decision["action"]
            self.store.update_message(message_id, status="observed", action=action, reason=f"would_{action}")
            payload = self._pending_payload(
                message_id,
                rfc_message_id=rfc_message_id,
                sender=sender,
                sender_name=sender_name,
                subject=subject,
                received_at=received_at,
                text=text,
                action=action,
                reason=f"observed:would_{action}",
                status="observed",
                extra={"decision": {"kind": decision["kind"], "action": action}},
            )
            write_pending(self.cfg, payload)
            self.audit.write("mail.observed", message_id=message_id, action=action)
            return

        if decision["kind"] == "invite":
            if not self.cfg.auto_invite:
                self._mark_pending(row, "auto_invite_disabled", action=decision["action"], text=text)
                return
            self._execute_invite(row, decision, text)
            return

        if decision["kind"] == "faq":
            if not self.cfg.faq:
                self._mark_pending(row, "faq_disabled", action="faq", text=text)
                return
            faq: FaqEntry = decision["faq"]
            body = faq.answer
            self.store.update_message(
                message_id,
                status="replying",
                action="faq",
                rule_id=faq.id,
                reply_body=body,
                reason="",
            )
            self._send_and_record(row, action="faq", body=body)
            return

        self._mark_pending(row, "no_rule_match", text=text)

    def _execute_invite(self, row: Dict[str, Any], decision: Dict[str, Any], text: str) -> None:
        message_id = row["message_id"]
        action = decision["action"]
        form: Dict[str, str] = decision["form"]
        entry: RosterEntry = decision["entry"]
        script: Optional[Tuple[bytes, str]] = None
        try:
            script = self._script_payload()
        except RuntimeError as exc:
            LOG.warning("lab_enroll.py unavailable for hash: %s", exc)

        self.store.update_message(message_id, status="inviting", action=action, reason="")
        try:
            invite = self.admin.create_invite(
                name=form["name"],
                student_id=form["student_id"],
                user=form["username"],
                ttl_hours=self.cfg.invite_ttl_hours,
                note="mail",
            )
        except EnrollAdminError as exc:
            self._mark_pending(
                row, f"invite_failed:{_short_error(exc)}", action=action, text=text
            )
            return

        invite_id = invite.get("id")
        self.store.update_message(
            message_id,
            invite_id=invite_id,
            invite_code=str(invite.get("code") or ""),
            invite_user=str(invite.get("user") or ""),
            status="invite_created",
        )
        self.audit.write(
            "mail.invite_created",
            message_id=message_id,
            action=action,
            invite_id=invite_id,
            user=str(invite.get("user") or ""),
        )
        try:
            body = self._build_invite_reply(invite=invite, form=form, script=script)
        except RuntimeError as exc:
            self.store.update_message(
                message_id, invite_code="", status="pending", reason=f"invite_reply_error:{_short_error(exc)}"
            )
            write_pending(
                self.cfg,
                self._pending_payload(
                    message_id,
                    rfc_message_id=row.get("rfc_message_id", ""),
                    sender=row.get("sender", ""),
                    sender_name=row.get("sender_name", ""),
                    subject=row.get("subject", ""),
                    received_at=row.get("received_at", ""),
                    text=text,
                    action=action,
                    reason=f"invite_reply_error:{_short_error(exc)}",
                    invite_id=invite_id,
                ),
            )
            self.audit.write(
                "mail.invite_reply_error",
                message_id=message_id,
                action=action,
                invite_id=invite_id,
            )
            return

        self.store.update_message(message_id, reply_body=body)
        row = self.store.get_message(message_id) or row
        self._send_and_record(row, action=action, body=body)

    def retry_failed_replies(self) -> int:
        sent = 0
        for row in self.store.list_by_status("reply_failed", limit=50):
            body = str(row.get("reply_body") or "")
            if not body:
                self.store.update_message(
                    row["message_id"],
                    status="pending",
                    reason="reply_body_missing",
                    invite_code="",
                )
                self.audit.write(
                    "mail.reply_failed_final",
                    message_id=row["message_id"],
                    action=row.get("action", ""),
                    invite_id=row.get("invite_id"),
                    reason="reply_body_missing",
                )
                continue
            since = self._day_start_iso()
            if self.store.count_replies_since(since) >= self.cfg.max_auto_replies_per_day:
                continue
            action = str(row.get("action") or "")
            if self._send_and_record(row, action=action, body=body):
                sent += 1
        return sent

    def run_cycle(self) -> Dict[str, Any]:
        retried = self.retry_failed_replies()
        rows = self.backend.list_inbox(self.cfg.inbox_limit)
        processed = 0
        ignored = 0
        for item in rows:
            if not isinstance(item, dict):
                continue
            message_id = str(item.get("message_id") or "")
            if not MSG_ID_RE.match(message_id):
                continue
            if self.store.get_message(message_id):
                continue
            sender, sender_name = _sender_of(item)
            rfc_message_id = str(item.get("rfc_message_id") or "")
            subject = str(item.get("subject") or "")
            received_at = str(item.get("created_at") or item.get("received_at") or "")
            if self._is_own_or_automated(sender):
                if self.store.insert_message(
                    message_id=message_id,
                    rfc_message_id=rfc_message_id,
                    sender=sender,
                    sender_name=sender_name,
                    subject=subject,
                    received_at=received_at,
                    status="ignored",
                    reason="automated_or_own_sender",
                ):
                    self.audit.write(
                        "mail.ignored", message_id=message_id, reason="automated_or_own_sender"
                    )
                    ignored += 1
                continue
            if rfc_message_id:
                prior = self.store.find_by_rfc(rfc_message_id)
                if prior:
                    if self.store.insert_message(
                        message_id=message_id,
                        rfc_message_id=rfc_message_id,
                        sender=sender,
                        sender_name=sender_name,
                        subject=subject,
                        received_at=received_at,
                        status="ignored",
                        reason="duplicate_rfc",
                    ):
                        self.audit.write("mail.ignored", message_id=message_id, reason="duplicate_rfc")
                        ignored += 1
                    continue
            try:
                data = self.backend.read_message(message_id)
            except BackendError as exc:
                self.audit.write(
                    "mail.read_failed",
                    message_id=message_id,
                    error=_short_error(exc),
                )
                if exc.auth_failed:
                    raise
                continue
            data = dict(data)
            data.setdefault("message_id", message_id)
            self._handle_read_message(data)
            processed += 1
        return {"retried": retried, "processed": processed, "ignored": ignored}

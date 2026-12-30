"""CLI for lab-mail: serve | once | status | pending | check-policy."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from typing import Dict, List, Optional

from . import __version__
from .backend import AgentMailCLI, BackendError, EnrollAdminCLI
from .config import ConfigError, config_path_from_env, load_config, load_policy
from .service import MailProcessor
from .state import Audit, StateStore, prepare_dirs

LOG = logging.getLogger("lab-mail")

# Agent Mail access tokens live about one hour; refresh well before expiry.
AUTH_REFRESH_INTERVAL_SECONDS = 1800
AUTH_REFRESH_RETRY_SECONDS = 60


def _log_cycle_result(result: Dict[str, int]) -> None:
    if any(result.values()):
        LOG.info("cycle result=%s", json.dumps(result))


def _refresh_mail_auth(backend: AgentMailCLI) -> bool:
    try:
        backend.refresh_auth()
    except BackendError as exc:
        LOG.warning("mail authorization refresh failed: %s", exc)
        return False
    LOG.info("mail authorization refreshed")
    return True


def _build(cfg, *, need_backend: bool = True):
    policy = load_policy(cfg.policy_path)
    prepare_dirs(cfg)
    store = StateStore(cfg.db_path)
    audit = Audit(cfg.audit_path)
    if not need_backend:
        return policy, store, audit, None, None
    backend = AgentMailCLI(cfg)
    admin = EnrollAdminCLI(cfg)
    return policy, store, audit, backend, admin


def cmd_serve(args) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        cfg = load_config(args.config)
        policy, store, audit, backend, admin = _build(cfg)
    except (ConfigError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    processor = MailProcessor(cfg, policy, store, backend, admin, audit)
    LOG.info(
        "lab-mail starting (mode=%s mailbox=%s auto_invite=%s faq=%s poll=%ss)",
        cfg.mode,
        cfg.mailbox or "-",
        cfg.auto_invite,
        cfg.faq,
        cfg.poll_interval_seconds,
    )
    next_refresh = time.monotonic()
    try:
        while True:
            if time.monotonic() >= next_refresh:
                if _refresh_mail_auth(backend):
                    next_refresh = time.monotonic() + AUTH_REFRESH_INTERVAL_SECONDS
                else:
                    next_refresh = time.monotonic() + AUTH_REFRESH_RETRY_SECONDS
            try:
                result = processor.run_cycle()
                _log_cycle_result(result)
            except BackendError as exc:
                LOG.error("mail backend error: %s", exc)
                if exc.auth_failed:
                    if _refresh_mail_auth(backend):
                        next_refresh = time.monotonic() + AUTH_REFRESH_INTERVAL_SECONDS
                        try:
                            result = processor.run_cycle()
                            _log_cycle_result(result)
                            time.sleep(cfg.poll_interval_seconds)
                            continue
                        except Exception:
                            LOG.exception("mail cycle failed after authorization refresh")
                    else:
                        LOG.error(
                            "mail authorization refresh failed; re-run root OAuth login if this persists"
                        )
                    time.sleep(min(300, cfg.poll_interval_seconds * 5))
                else:
                    time.sleep(cfg.poll_interval_seconds)
                continue
            except Exception:
                LOG.exception("mail cycle failed")
                time.sleep(min(30, cfg.poll_interval_seconds))
                continue
            time.sleep(cfg.poll_interval_seconds)
    except KeyboardInterrupt:
        return 0
    finally:
        store.close()


def cmd_once(args) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        cfg = load_config(args.config)
        policy, store, audit, backend, admin = _build(cfg)
    except (ConfigError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    processor = MailProcessor(cfg, policy, store, backend, admin, audit)
    try:
        result = processor.run_cycle()
    except BackendError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    finally:
        store.close()
    print(json.dumps(result, ensure_ascii=False))
    return 0


def _pending_summary(cfg) -> List[Dict]:
    items: List[Dict] = []
    try:
        names = sorted(name for name in os.listdir(cfg.pending_dir) if name.endswith(".json"))
    except OSError:
        names = []
    for name in names:
        path = os.path.join(cfg.pending_dir, name)
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, json.JSONDecodeError):
            continue
        sender = data.get("from") or {}
        items.append(
            {
                "file": path,
                "message_id": data.get("message_id", ""),
                "sender": sender.get("email", "") if isinstance(sender, dict) else "",
                "subject": data.get("subject", ""),
                "action": data.get("action", ""),
                "reason": data.get("reason", ""),
                "status": data.get("status", ""),
                "created_at": data.get("created_at", ""),
            }
        )
    return items


def cmd_status(args) -> int:
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    info: Dict = {
        "version": __version__,
        "config": args.config or config_path_from_env(),
        "mode": cfg.mode,
        "auto_invite": cfg.auto_invite,
        "faq": cfg.faq,
        "mailbox": cfg.mailbox or None,
        "policy_path": cfg.policy_path,
        "state_dir": cfg.state_dir,
        "cli_bin": cfg.cli_bin,
        "pending": 0,
    }
    try:
        policy = load_policy(cfg.policy_path)
        info["roster_count"] = len(policy.roster)
        info["faq_count"] = len(policy.faq)
    except ConfigError as exc:
        info["policy_error"] = str(exc)
    try:
        store = StateStore(cfg.db_path)
        try:
            info["messages"] = store.counts()
        finally:
            store.close()
    except Exception as exc:  # pragma: no cover - diagnostics only
        info["state_error"] = str(exc)
    try:
        info["pending"] = len(_pending_summary(cfg))
    except Exception:
        pass
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_pending(args) -> int:
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    items = _pending_summary(cfg)
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    if not items:
        print("（暂无待处理邮件）")
        return 0
    for item in items:
        print(
            f"{item['created_at']}\t{item['reason']}\t{item['sender']}\t"
            f"{item['subject']}\t{item['message_id']}"
        )
    return 0


def cmd_check(args) -> int:
    try:
        cfg = load_config(args.config)
        policy = load_policy(cfg.policy_path)
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "ok": True,
                "mode": cfg.mode,
                "auto_invite": cfg.auto_invite,
                "faq": cfg.faq,
                "roster": len(policy.roster),
                "faq_entries": len(policy.faq),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lab-mail", description="课题组工作站规则邮件桥（Agent Mail CLI）")
    parser.add_argument("--version", action="version", version=f"lab-mail {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="持续轮询并处理邮件（systemd 用）")
    p_serve.add_argument("--config", default=None)
    p_serve.set_defaults(func=cmd_serve)

    p_once = sub.add_parser("once", help="执行一轮轮询后退出")
    p_once.add_argument("--config", default=None)
    p_once.set_defaults(func=cmd_once)

    p_status = sub.add_parser("status", help="查看运行模式、策略数量与状态统计")
    p_status.add_argument("--config", default=None)
    p_status.set_defaults(func=cmd_status)

    p_pending = sub.add_parser("pending", help="列出待处理邮件元数据（不打印正文）")
    p_pending.add_argument("--config", default=None)
    p_pending.add_argument("--json", action="store_true")
    p_pending.set_defaults(func=cmd_pending)

    p_check = sub.add_parser("check-policy", help="校验配置与策略文件")
    p_check.add_argument("--config", default=None)
    p_check.set_defaults(func=cmd_check)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

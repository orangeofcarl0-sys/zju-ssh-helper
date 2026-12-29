"""CLI for lab-enroll: serve | invite | list | revoke | status | cert-fingerprint."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import __version__
from .admin import (
    cert_fingerprint,
    create_invite,
    format_enrollments,
    format_invites,
    invite_message,
)
from .config import ConfigError, config_path_from_env, load_config
from .keys import PubKeyError, parse_host_key
from .server import EnrollApp, load_package, serve
from .store import Store, StoreError


def _load_store(cfg):
    return Store(cfg.db_path)


def cmd_serve(args) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        cfg = load_config(args.config)
        serve(cfg)
    except (ConfigError, FileNotFoundError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    return 0


def cmd_invite(args) -> int:
    try:
        cfg = load_config(args.config)
        store = _load_store(cfg)
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    try:
        invite = create_invite(
            cfg,
            store,
            name=args.name,
            student_id=args.student_id,
            user=args.user,
            note=args.note or "",
            ttl_hours=args.ttl_hours,
        )
    except StoreError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    finally:
        store.close()
    fp = cert_fingerprint(cfg.tls_cert)
    if args.json:
        out = dict(invite)
        out["server_url"] = cfg.server_url
        out["tls_fingerprint"] = fp
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(invite_message(cfg, invite, fp))
    return 0


def cmd_list(args) -> int:
    try:
        cfg = load_config(args.config)
        store = _load_store(cfg)
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    try:
        if args.json:
            print(
                json.dumps(
                    {"invites": store.list_invites(), "enrollments": store.list_enrollments()},
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print("== 邀请 ==")
            print(format_invites(store.list_invites()))
            print()
            print("== 已登记成员 ==")
            print(format_enrollments(store.list_enrollments()))
    finally:
        store.close()
    return 0


def cmd_revoke(args) -> int:
    if args.id is None and not args.code:
        print("错误：需要 --id 或 --code", file=sys.stderr)
        return 2
    try:
        cfg = load_config(args.config)
        store = _load_store(cfg)
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    try:
        invite = store.revoke_invite(invite_id=args.id, code=args.code)
    except StoreError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    finally:
        store.close()
    print(f"已撤销邀请 #{invite['id']}（用户 {invite['user']}）")
    return 0


def cmd_status(args) -> int:
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    info = {
        "version": __version__,
        "config": args.config or config_path_from_env(),
        "bind": cfg.bind,
        "port": cfg.port,
        "server_url": cfg.server_url,
        "tls_cert": cfg.tls_cert,
        "tls_fingerprint": cert_fingerprint(cfg.tls_cert),
        "state_dir": cfg.state_dir,
        "workspace_root_linux": cfg.workspace_root_linux,
        "workspace_root_windows": cfg.workspace_root_windows,
        "member_group": cfg.member_group,
    }
    try:
        info["package"] = {
            k: v for k, v in load_package(cfg.package_path).items() if k != "path"
        }
    except (OSError, ValueError) as exc:
        info["package_error"] = str(exc)
    try:
        info["host_key"] = parse_host_key(cfg.host_public_key_path)["fingerprint"]
    except (OSError, PubKeyError) as exc:
        info["host_key_error"] = str(exc)
    try:
        store = Store(cfg.db_path)
        try:
            info["counts"] = store.counts()
        finally:
            store.close()
    except Exception as exc:  # pragma: no cover - diagnostics only
        info["store_error"] = str(exc)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_cert_fingerprint(args) -> int:
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    fp = cert_fingerprint(cfg.tls_cert)
    if not fp:
        print(f"错误：无法读取证书 {cfg.tls_cert}", file=sys.stderr)
        return 2
    print(fp)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lab-enroll", description="一次性邀请自助开户服务/管理工具")
    parser.add_argument("--version", action="version", version=f"lab-enroll {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="运行 HTTPS 登记服务（前台；生产用 systemd）")
    p_serve.add_argument("--config", default=None)
    p_serve.set_defaults(func=cmd_serve)

    p_invite = sub.add_parser("invite", help="签发一次性邀请")
    p_invite.add_argument("--name", required=True, help="成员姓名")
    p_invite.add_argument("--student-id", required=True, help="学号或工号")
    p_invite.add_argument("--user", required=True, help="分配的 Linux 用户名（已存在则沿用，无 sudo）")
    p_invite.add_argument("--note", default="", help="备注（用途/设备等）")
    p_invite.add_argument("--ttl-hours", type=int, default=None, help="有效期（小时，默认取配置）")
    p_invite.add_argument("--config", default=None)
    p_invite.add_argument("--json", action="store_true", help="输出 JSON（仍含邀请码，仅管理员可见）")
    p_invite.set_defaults(func=cmd_invite)

    p_list = sub.add_parser("list", help="列出邀请与已登记成员")
    p_list.add_argument("--config", default=None)
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_revoke = sub.add_parser("revoke", help="撤销未使用的邀请")
    p_revoke.add_argument("--id", type=int, default=None)
    p_revoke.add_argument("--code", default=None)
    p_revoke.add_argument("--config", default=None)
    p_revoke.set_defaults(func=cmd_revoke)

    p_status = sub.add_parser("status", help="查看服务配置/证书/安装包状态")
    p_status.add_argument("--config", default=None)
    p_status.set_defaults(func=cmd_status)

    p_fp = sub.add_parser("cert-fingerprint", help="打印 TLS 证书指纹")
    p_fp.add_argument("--config", default=None)
    p_fp.set_defaults(func=cmd_cert_fingerprint)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

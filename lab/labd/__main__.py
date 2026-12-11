"""labd entrypoint."""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time

from . import __version__, auth
from .config import Config
from .db import Database
from .events import EventBus
from .executor import ExecutorRegistry
from .rpc import RPC
from .scheduler import Scheduler
from .server import make_server


def build_logging(log_dir: str, level: str) -> None:
    os.makedirs(log_dir, exist_ok=True)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format=fmt,
        handlers=[
            logging.FileHandler(os.path.join(log_dir, "labd.log"), encoding="utf-8"),
            logging.StreamHandler(sys.stderr),
        ],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="labd")
    parser.add_argument("--config", default="/opt/lab/etc/labd.json")
    parser.add_argument("--db", default=None)
    parser.add_argument("--socket", default=None)
    parser.add_argument("--log-dir", default=None)
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args(argv)

    if args.version:
        print(__version__)
        return 0

    config = Config.load(args.config)
    if args.db:
        config.db = args.db
    if args.socket:
        config.socket = args.socket
    if args.log_dir:
        config.log_dir = args.log_dir
    build_logging(config.log_dir, args.log_level)
    log = logging.getLogger("labd")

    db = Database(config.db)
    auth.sync_users(db, config.admin_uid, config.executor_name, config.operator_users)
    events = EventBus(db)
    registry = ExecutorRegistry(db)
    # Queue/worker bindings are in-memory only: anything the previous process had
    # admitted or was running must be repaired before the scheduler starts, or it
    # stays stranded forever (`systemctl restart labd` is routine here).
    repaired = registry.reconcile_startup()
    if repaired["requeued"] or repaired["orphaned"]:
        log.info(
            "startup reconcile: requeued=%s orphaned=%s",
            repaired["requeued"],
            repaired["orphaned"],
        )
    scheduler = Scheduler(db, events, registry, config)
    rpc = RPC(db, config, events, registry, scheduler)
    server = make_server(config.socket, rpc)

    scheduler.start()
    log.info("labd %s started (db=%s socket=%s)", __version__, config.db, config.socket)

    stop = threading.Event()

    def _shutdown(signum, _frame):
        log.info("signal %s, shutting down", signum)
        stop.set()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    thread = threading.Thread(target=server.serve_forever, name="labd-rpc", daemon=True)
    thread.start()
    while not stop.is_set():
        time.sleep(0.5)
    server.shutdown()
    scheduler.stop()
    scheduler.join(timeout=5)
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

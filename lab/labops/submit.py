"""Submit one shadow-gate request into the station-side inbox.

Usage:
  python -m labops.submit --file request.json
  echo '{"command":"dir","cwd":"..."}' | python -m labops.submit

The file is written atomically as <request-id>.json. Re-submitting identical
content is idempotent; a different body under the same id is rejected.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from .guard import Request


class SubmitError(Exception):
    pass


def _expand(value: str) -> str:
    """Expand %NAME% variables without relying on cmd.exe."""
    import re

    def repl(match: "re.Match[str]") -> str:
        name = match.group(1)
        return os.environ.get(name, match.group(0))

    return re.sub(r"%([^%]+)%", repl, value)


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def normalize(data: Dict[str, Any]) -> Dict[str, Any]:
    request = Request.from_dict(data)
    normalized = {
        "id": request.id,
        "user": request.user,
        "command": request.command,
        "cwd": request.cwd,
        "shell": request.shell,
        "source": request.source or "labops-submit",
        "argv": list(request.argv),
    }
    if not normalized["id"]:
        body = {
            "user": normalized["user"],
            "command": normalized["command"],
            "cwd": normalized["cwd"],
            "shell": normalized["shell"],
            "source": normalized["source"],
            "argv": normalized["argv"],
        }
        digest = hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()
        normalized["id"] = f"req-{digest[:32]}"
    return normalized


def write_request(inbox: Path, data: Dict[str, Any]) -> Dict[str, Any]:
    request = normalize(data)
    inbox.mkdir(parents=True, exist_ok=True)
    target = inbox / f"{request['id']}.json"
    body = json.dumps(request, ensure_ascii=False, indent=2) + "\n"
    if target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SubmitError(f"已有文件无法解析：{target}") from exc
        if canonical_json(existing) == canonical_json(request):
            return {"ok": True, "created": False, "request_id": request["id"], "path": str(target)}
        raise SubmitError(f"inbox 已存在不同内容的 {request['id']}.json")

    fd, temp_name = tempfile.mkstemp(prefix=f".{request['id']}.", suffix=".tmp", dir=inbox)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise
    return {"ok": True, "created": True, "request_id": request["id"], "path": str(target)}


def default_inbox() -> Path:
    raw = os.environ.get("LABOPS_INBOX", "")
    if not raw and os.environ.get("ProgramData"):
        raw = os.path.join(os.environ["ProgramData"], "lab", "labops", "inbox")
    if not raw:
        raw = str(Path.home() / ".local" / "state" / "labops" / "inbox")
    return Path(_expand(raw))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="labops.submit")
    parser.add_argument("--inbox", default="", help="inbox directory (default: LABOPS_INBOX)")
    parser.add_argument("--file", default="", help="request JSON file (default: stdin)")
    args = parser.parse_args(argv)

    try:
        if args.file:
            data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        else:
            data = json.loads(sys.stdin.read())
        result = write_request(Path(args.inbox) if args.inbox else default_inbox(), data)
    except (SubmitError, ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

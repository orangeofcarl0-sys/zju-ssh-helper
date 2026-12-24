"""Policy-gate CLI: read JSONL requests, print JSONL decisions.

Example:
  echo '{"id":"1","user":"lzy","command":"dir","cwd":"D:\\\\lab-data\\\\lzy"}' | python -m labops
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .guard import Request
from .pipeline import Gate


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="labops")
    parser.add_argument("--min-confidence", type=float, default=0.8)
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args(argv)

    if args.version:
        from . import __version__

        print(json.dumps({"name": "labops", "version": __version__}))
        return 0

    gate = Gate(min_confidence=args.min_confidence, shadow=True)
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
            request = Request.from_dict(data)
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
            continue
        decision = gate.evaluate(request)
        output = {
            "id": request.id,
            "user": request.user,
            "command": request.command,
            "cwd": request.cwd,
        }
        output.update(decision.as_dict())
        print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

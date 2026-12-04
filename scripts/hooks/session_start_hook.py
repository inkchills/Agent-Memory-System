#!/usr/bin/env python3
"""Cursor sessionStart hook: inject the memory usage note and hot set."""
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from memlib import clock, hot, inbox, store  # noqa: E402


def handle(payload: dict) -> dict:
    roots = payload.get("workspace_roots") or []
    cwd = Path(roots[0]) if roots else Path.home()
    today = clock.today()
    inbox.prune(today)
    return {"additional_context": hot.render(cwd, today)}


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        out = handle(json.loads(raw or "{}"))
    except Exception:  # a broken hook must never block the agent
        try:
            store.append_log(store.personal_root(), "hook-errors.jsonl", {"hook": "sessionStart", "error": traceback.format_exc()})
        except Exception:
            pass
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))


if __name__ == "__main__":
    main()

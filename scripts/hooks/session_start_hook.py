#!/usr/bin/env python3
"""Cursor sessionStart hook: inject the memory usage note and hot set."""
import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SKILL_DIR = Path(__file__).resolve().parents[2]
PYYAML_HINT = f"missing dependency PyYAML: run python -m pip install -r {SKILL_DIR / 'requirements.txt'}"


def handle(payload: dict) -> dict:
    from memlib import clock, events, hot, inbox

    roots = payload.get("workspace_roots") or []
    cwd = Path(roots[0]) if roots else Path.home()
    today = clock.today()
    for upkeep in (inbox.prune, inbox.prune_hook_state):
        try:
            upkeep(today)
        except Exception:  # upkeep failures must not cost the session its hot set
            _log_error("sessionStart")
    try:
        context = hot.render(cwd, today)
        hot_lines = hot.count_hot_lines(context)
    except Exception:  # a broken card must not cost the session its usage note
        _log_error("sessionStart")
        context = hot.USAGE_NOTE.format(memctl=hot.memctl_path())
        hot_lines = 0
    events.record("inject", tokens=hot.estimate_tokens(context), hot_lines=hot_lines)
    return {"additional_context": context}


def _log_error(hook: str) -> None:
    try:
        root = Path(os.environ.get("MEMORY_HOME") or Path.home() / ".cursor" / "memory")
        root.mkdir(parents=True, exist_ok=True)
        error = traceback.format_exc()
        exc = sys.exc_info()[1]
        if isinstance(exc, ModuleNotFoundError) and exc.name == "yaml":
            error = f"{PYYAML_HINT}\n{error}"
        record = {"ts": datetime.now().replace(microsecond=0).isoformat(), "hook": hook, "error": error}
        with (root / "hook-errors.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        out = handle(json.loads(raw or "{}"))
    except Exception:  # a broken hook must never block the agent
        _log_error("sessionStart")
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))


if __name__ == "__main__":
    main()

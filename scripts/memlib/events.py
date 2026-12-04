"""Runtime events (inject, recall, correction) in the personal layer, read by `memctl eval`."""
from __future__ import annotations

from datetime import datetime

from . import store

EVENTS = "events.jsonl"


def record(kind: str, **fields) -> None:
    try:
        store.append_log(store.personal_root(), EVENTS, {"kind": kind, **fields})
    except (OSError, TypeError, ValueError):
        pass


def timestamp(entry: dict) -> datetime | None:
    """Naive timestamp of a log entry, or None when missing or malformed."""
    try:
        ts = datetime.fromisoformat(entry["ts"])
    except (KeyError, TypeError, ValueError):
        return None
    return ts if ts.tzinfo is None else None


def read(since: datetime | None = None, kind: str | None = None) -> list[dict]:
    result = []
    for entry in store.read_log(store.personal_root(), EVENTS):
        ts = timestamp(entry)
        if ts is None or not isinstance(entry.get("kind"), str):
            continue
        if (since is None or ts >= since) and (kind is None or entry["kind"] == kind):
            result.append(entry)
    return result

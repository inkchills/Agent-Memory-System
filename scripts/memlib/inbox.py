"""Queue of transcripts awaiting batch distillation (personal layer only)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import clock, store

INBOX = "inbox.jsonl"
RETENTION_DAYS = 30


def entries() -> list[dict]:
    return store.read_log(store.personal_root(), INBOX)


def add(transcript: str, conversation_id: str, signals: str) -> None:
    kept = [e for e in entries() if e.get("transcript") != transcript]
    kept.append({"ts": clock.now_iso(), "transcript": transcript, "conversation_id": conversation_id, "signals": signals})
    store.write_log(store.personal_root(), INBOX, kept)


def done(transcript: str) -> bool:
    current = entries()
    kept = [e for e in current if e.get("transcript") != transcript]
    if len(kept) == len(current):
        return False
    store.write_log(store.personal_root(), INBOX, kept)
    return True


def _timestamp(entry: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(entry["ts"])
    except (KeyError, TypeError, ValueError):
        return None


def prune(today: date) -> int:
    cutoff = datetime.combine(today - timedelta(days=RETENTION_DAYS), datetime.min.time())
    current = entries()
    kept = [e for e in current if (ts := _timestamp(e)) is not None and ts >= cutoff]
    if len(kept) != len(current):
        store.write_log(store.personal_root(), INBOX, kept)
    return len(current) - len(kept)

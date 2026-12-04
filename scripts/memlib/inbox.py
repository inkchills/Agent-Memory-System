"""Queue of transcripts awaiting batch distillation (personal layer only)."""
from __future__ import annotations

import contextlib
import json
import os
import time
from datetime import date, datetime, timedelta

from . import clock, store

INBOX = "inbox.jsonl"
HOOK_STATE = "hook-state.json"
RETENTION_DAYS = 30
REPLACE_RETRIES = 3
REPLACE_DELAY = 0.05


def entries() -> list[dict]:
    return store.read_log(store.personal_root(), INBOX)


def add(transcript: str, conversation_id: str, signals: str) -> None:
    kept = [e for e in entries() if e.get("transcript") != transcript]
    kept.append({"ts": clock.now_iso(), "transcript": transcript, "conversation_id": conversation_id, "signals": signals})
    store.write_log(store.personal_root(), INBOX, kept)


def _audit_removal(action: str, entry: dict, reason: str) -> None:
    record = {"action": action, "transcript": entry.get("transcript"), "reason": reason}
    if "ts" in entry:
        record["entry_ts"] = entry["ts"]  # "ts" itself is the removal time stamped by append_log
    if "signals" in entry:
        record["signals"] = entry["signals"]
    store.append_log(store.personal_root(), "audit.jsonl", record)


def done(transcript: str, reason: str = "done") -> bool:
    current = entries()
    kept = [e for e in current if e.get("transcript") != transcript]
    if len(kept) == len(current):
        return False
    store.write_log(store.personal_root(), INBOX, kept)
    for entry in current:
        if entry.get("transcript") == transcript:
            _audit_removal("inbox-done", entry, reason)
    return True


def _timestamp(entry: dict) -> datetime | None:
    try:
        ts = datetime.fromisoformat(entry["ts"])
    except (KeyError, TypeError, ValueError):
        return None
    return ts if ts.tzinfo is None else None


def _cutoff(today: date) -> datetime:
    return datetime.combine(today - timedelta(days=RETENTION_DAYS), datetime.min.time())


def prune(today: date) -> int:
    cutoff = _cutoff(today)
    kept, removed = [], []
    for entry in entries():
        ts = _timestamp(entry)
        if ts is None:
            removed.append((entry, "malformed"))
        elif ts < cutoff:
            removed.append((entry, "expired"))
        else:
            kept.append(entry)
    if removed:
        store.write_log(store.personal_root(), INBOX, kept)
        for entry, reason in removed:
            _audit_removal("inbox-prune", entry, reason)
    return len(removed)


def load_hook_state() -> dict:
    try:
        state = json.loads((store.personal_root() / HOOK_STATE).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return state if isinstance(state, dict) else {}


def save_hook_state(state: dict) -> None:
    root = store.personal_root()
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"{HOOK_STATE}.{os.getpid()}.tmp"
    try:
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        for attempt in range(REPLACE_RETRIES + 1):
            try:
                os.replace(tmp, root / HOOK_STATE)
                return
            except PermissionError:  # Windows: another hook process holds hook-state.json open
                if attempt == REPLACE_RETRIES:
                    raise
                time.sleep(REPLACE_DELAY)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def prune_hook_state(today: date) -> int:
    cutoff = _cutoff(today)
    state = load_hook_state()
    kept = {k: v for k, v in state.items() if isinstance(v, dict) and (ts := _timestamp(v)) is not None and ts >= cutoff}
    if len(kept) != len(state):
        save_hook_state(kept)
    return len(state) - len(kept)

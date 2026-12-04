import os
from datetime import date

import pytest

from memlib import audit, inbox, store


def _inbox_audit():
    return [e for e in store.read_log(store.personal_root(), "audit.jsonl") if str(e.get("action", "")).startswith("inbox-")]


def _flaky_replace(monkeypatch, failures):
    real = os.replace
    calls = []

    def replace(src, dst):
        calls.append(str(src))
        if failures is None or len(calls) <= failures:
            raise PermissionError("locked")
        return real(src, dst)

    monkeypatch.setattr(inbox.os, "replace", replace)
    monkeypatch.setattr(inbox.time, "sleep", lambda seconds: None)
    return calls


def test_add_dedupes_and_done(env):
    inbox.add("a.jsonl", "c1", "x")
    inbox.add("a.jsonl", "c1", "y")
    assert [e["signals"] for e in inbox.entries()] == ["y"]
    assert inbox.done("a.jsonl")
    assert inbox.entries() == []
    assert not inbox.done("a.jsonl")


def test_prune_old(env):
    store.write_log(store.personal_root(), inbox.INBOX, [
        {"ts": "2026-10-01T00:00:00", "transcript": "old"},
        {"ts": "2026-12-01T00:00:00", "transcript": "new"},
    ])
    assert inbox.prune(date(2026, 12, 4)) == 1
    assert [e["transcript"] for e in inbox.entries()] == ["new"]


def test_prune_drops_entries_with_bad_ts(env):
    store.write_log(store.personal_root(), inbox.INBOX, [
        {"transcript": "no-ts"},
        {"ts": "yesterday", "transcript": "bad-ts"},
        {"ts": "2026-12-01T00:00:00", "transcript": "new"},
    ])
    assert inbox.prune(date(2026, 12, 4)) == 2
    assert [e["transcript"] for e in inbox.entries()] == ["new"]


def test_prune_treats_aware_ts_as_malformed(env):
    store.write_log(store.personal_root(), inbox.INBOX, [
        {"ts": "2026-12-01T00:00:00+08:00", "transcript": "aware"},
        {"ts": "2026-12-01T00:00:00", "transcript": "new"},
    ])
    assert inbox.prune(date(2026, 12, 4)) == 1
    assert [e["transcript"] for e in inbox.entries()] == ["new"]
    assert [(e["transcript"], e["reason"]) for e in _inbox_audit()] == [("aware", "malformed")]


def test_prune_hook_state_drops_aware_ts(env):
    inbox.save_hook_state({"aware": {"last_line": 1, "ts": "2026-12-03T00:00:00Z"},
                           "fresh": {"last_line": 1, "ts": "2026-12-03T00:00:00"}})
    assert inbox.prune_hook_state(date(2026, 12, 4)) == 1
    assert list(inbox.load_hook_state()) == ["fresh"]


def test_done_on_empty_inbox_does_not_create_file(env):
    assert not inbox.done("x")
    assert not (store.personal_root() / inbox.INBOX).exists()


def test_done_audits_removed_entry(env):
    store.write_log(store.personal_root(), inbox.INBOX, [
        {"ts": "2026-12-03T10:00:00", "transcript": "a.jsonl", "conversation_id": "c1", "signals": "L3 记住"},
    ])
    assert inbox.done("a.jsonl")
    [line] = _inbox_audit()
    assert line["action"] == "inbox-done"
    assert line["transcript"] == "a.jsonl"
    assert line["reason"] == "done"
    assert line["entry_ts"] == "2026-12-03T10:00:00"
    assert line["signals"] == "L3 记住"
    assert line["ts"] != "2026-12-03T10:00:00"


def test_done_passes_custom_reason(env):
    inbox.add("a.jsonl", "c1", "x")
    assert inbox.done("a.jsonl", reason="no durable signal")
    assert [e["reason"] for e in _inbox_audit()] == ["no durable signal"]


def test_done_without_match_and_add_dedupe_write_no_audit(env):
    inbox.add("a.jsonl", "c1", "x")
    inbox.add("a.jsonl", "c1", "y")
    assert not inbox.done("other.jsonl")
    assert _inbox_audit() == []


def test_prune_audits_expired_and_malformed(env):
    store.write_log(store.personal_root(), inbox.INBOX, [
        {"ts": "2026-10-01T00:00:00", "transcript": "old", "signals": "s"},
        {"transcript": "no-ts"},
        {"ts": "yesterday", "transcript": "bad-ts"},
        {"ts": "2026-12-01T00:00:00", "transcript": "new"},
    ])
    assert inbox.prune(date(2026, 12, 4)) == 3
    lines = {e["transcript"]: e for e in _inbox_audit()}
    assert set(lines) == {"old", "no-ts", "bad-ts"}
    assert all(e["action"] == "inbox-prune" for e in lines.values())
    assert lines["old"]["reason"] == "expired"
    assert lines["old"]["entry_ts"] == "2026-10-01T00:00:00" and lines["old"]["signals"] == "s"
    assert lines["no-ts"]["reason"] == "malformed"
    assert "entry_ts" not in lines["no-ts"] and "signals" not in lines["no-ts"]
    assert lines["bad-ts"]["reason"] == "malformed" and lines["bad-ts"]["entry_ts"] == "yesterday"


def test_prune_with_nothing_to_remove_writes_no_audit(env):
    inbox.add("a.jsonl", "c1", "x")
    assert inbox.prune(date(2026, 12, 4)) == 0
    assert _inbox_audit() == []


def test_audit_tolerates_inbox_entries(env):
    store.append_log(store.personal_root(), "audit.jsonl", {"action": audit.REVIEW_MARK})
    review_ts = audit._last_review_ts()
    inbox.add("a.jsonl", "c1", "x")
    inbox.done("a.jsonl")
    store.write_log(store.personal_root(), inbox.INBOX, [{"transcript": "no-ts"}])
    inbox.prune(date(2026, 12, 4))
    assert len(_inbox_audit()) == 2
    assert audit._last_review_ts() == review_ts
    report = audit.run(env.project, date(2026, 12, 4))
    assert report.errors == [] and report.auto_published == []


def test_save_hook_state_uses_per_process_tmp(env, monkeypatch):
    calls = _flaky_replace(monkeypatch, failures=0)
    inbox.save_hook_state({"c1": {"last_line": 1}})
    assert calls == [str(env.personal / f"hook-state.json.{os.getpid()}.tmp")]
    assert inbox.load_hook_state() == {"c1": {"last_line": 1}}


def test_save_hook_state_retries_permission_error(env, monkeypatch):
    calls = _flaky_replace(monkeypatch, failures=2)
    inbox.save_hook_state({"c1": {"last_line": 2}})
    assert len(calls) == 3
    assert inbox.load_hook_state() == {"c1": {"last_line": 2}}
    assert list(env.personal.glob("*.tmp")) == []


def test_save_hook_state_gives_up_and_cleans_tmp(env, monkeypatch):
    calls = _flaky_replace(monkeypatch, failures=None)
    with pytest.raises(PermissionError):
        inbox.save_hook_state({"c1": {"last_line": 3}})
    assert len(calls) == 4
    assert list(env.personal.glob("*.tmp")) == []
    assert inbox.load_hook_state() == {}

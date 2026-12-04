import os
from datetime import date

import pytest

from memlib import inbox, store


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


def test_done_on_empty_inbox_does_not_create_file(env):
    assert not inbox.done("x")
    assert not (store.personal_root() / inbox.INBOX).exists()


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

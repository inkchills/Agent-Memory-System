from datetime import date

from memlib import inbox, store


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

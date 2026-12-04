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

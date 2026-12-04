import json
from datetime import datetime
from types import SimpleNamespace

from factory import put_card, write_transcript
from memlib import cli, events, hot, recall, store
from test_hooks import load_hook, payload


def _write_events(env, lines):
    (env.personal / events.EVENTS).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def test_record_and_read(env):
    events.record("recall", keywords=["日志"], hits=0, tokens=7)
    [entry] = events.read()
    assert entry["kind"] == "recall" and entry["keywords"] == ["日志"] and entry["hits"] == 0
    assert datetime.fromisoformat(entry["ts"])


def test_read_filters_by_kind_and_since(env):
    _write_events(env, [
        json.dumps({"ts": "2026-11-01T10:00:00", "kind": "recall", "hits": 1}),
        json.dumps({"ts": "2026-12-01T10:00:00", "kind": "recall", "hits": 2}),
        json.dumps({"ts": "2026-12-02T10:00:00", "kind": "inject", "tokens": 120}),
    ])
    assert [e["hits"] for e in events.read(kind="recall")] == [1, 2]
    assert [e["kind"] for e in events.read(since=datetime(2026, 11, 15))] == ["recall", "inject"]
    assert [e["hits"] for e in events.read(since=datetime(2026, 11, 15), kind="recall")] == [2]


def test_read_skips_malformed_entries(env):
    _write_events(env, [
        "not json",
        "[1, 2]",
        json.dumps({"kind": "recall"}),
        json.dumps({"ts": "yesterday", "kind": "recall"}),
        json.dumps({"ts": "2026-12-01T10:00:00+08:00", "kind": "recall"}),
        json.dumps({"ts": "2026-12-01T10:00:00"}),
        json.dumps({"ts": "2026-12-01T10:00:00", "kind": "inject", "tokens": 1}),
    ])
    assert [e["kind"] for e in events.read(since=datetime(2026, 1, 1))] == ["inject"]


def test_record_never_raises(env, monkeypatch):
    blocker = env.tmp / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("MEMORY_HOME", str(blocker))
    events.record("inject", tokens=1, hot_lines=0)
    assert events.read() == []


def test_recall_command_records_event(env, capsys):
    put_card(store.get_layer("personal", env.project))
    assert cli.main(["recall", "powershell"]) == 0
    out = capsys.readouterr().out
    assert cli.main(["recall", "nothing-matches-this"]) == 0
    empty = capsys.readouterr().out
    hit, miss = events.read(kind="recall")
    assert hit["keywords"] == ["powershell"] and hit["hits"] == 1
    assert hit["tokens"] == hot.estimate_tokens(out.rstrip("\n"))
    assert miss["hits"] == 0 and miss["tokens"] == hot.estimate_tokens(empty.rstrip("\n"))


def _fail_events(monkeypatch):
    original = store.append_log

    def append_log(root, name, entry):
        if name == events.EVENTS:
            raise PermissionError("events.jsonl is locked")
        original(root, name, entry)

    monkeypatch.setattr(store, "append_log", append_log)


def test_recall_survives_event_failure(env, capsys, monkeypatch):
    put_card(store.get_layer("personal", env.project))
    _fail_events(monkeypatch)
    assert cli.main(["recall", "powershell"]) == 0
    assert "UTF8" in capsys.readouterr().out


def test_session_start_records_inject(env):
    put_card(store.get_layer("personal", env.project), pinned=True)
    out = load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    [event] = events.read(kind="inject")
    assert event["tokens"] == hot.estimate_tokens(out["additional_context"])
    assert event["hot_lines"] == 1


def test_session_start_records_inject_on_fallback(env, monkeypatch):
    def boom(cwd, today):
        raise RuntimeError("render broke")

    monkeypatch.setattr(hot, "render", boom)
    out = load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    [event] = events.read(kind="inject")
    assert event["hot_lines"] == 0 and event["tokens"] == hot.estimate_tokens(out["additional_context"])


def test_session_start_survives_event_failure(env, monkeypatch):
    _fail_events(monkeypatch)
    out = load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    assert "memctl.py" in out["additional_context"]


def test_count_hot_lines():
    assert hot.count_hot_lines("note") == 0
    assert hot.count_hot_lines(f"note\n{hot.HOT_HEADER}\n- a\n- b\n（有 1 张候选记忆待确认）") == 2


def test_stop_records_correction_with_flagged_subjects(env):
    personal = store.get_layer("personal", env.project)
    transcript = env.tmp / "t.jsonl"
    turns = [("user", "PowerShell 乱码怎么办"), ("assistant", "先设 UTF8")]
    write_transcript(transcript, turns)
    card = put_card(personal)
    recall.record_usage([recall.Hit(card, personal, 1)])
    write_transcript(transcript, turns + [("user", "不对，还是乱码"), ("assistant", "抱歉")])
    load_hook("stop_hook").handle(payload(transcript, env))
    [event] = events.read(kind="correction")
    assert event["conversation"] == "c1"
    assert event["flagged"] == [card.id]
    assert event["subjects"] == ["powershell.output-encoding"]


def test_stop_records_correction_without_flagged_cards(env):
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "怎么配置代理"), ("assistant", "改 settings"),
                                  ("user", "不对，不是这个文件"), ("assistant", "抱歉")])
    load_hook("stop_hook").handle(payload(transcript, env))
    [event] = events.read(kind="correction")
    assert event["flagged"] == [] and event["subjects"] == []


def test_stop_subjects_resolve_each_id_once_project_first(env):
    project = store.get_layer("project", env.project)
    personal = store.get_layer("personal", env.project)
    put_card(project, id="pitfall-proj", scope="project", subject="proj.subject")
    put_card(personal, id="pitfall-pers", subject="pers.subject")
    calls = []

    def find_card(layer, card_id, sub):
        calls.append((layer.name, card_id))
        return store.find_card(layer, card_id, sub)

    fake = SimpleNamespace(layers=store.layers, find_card=find_card)
    subjects = load_hook("stop_hook")._subjects(["pitfall-proj", "pitfall-pers", "missing-card"], env.project, fake)
    assert subjects == ["proj.subject", "pers.subject"]
    assert calls == [("project", "pitfall-proj"), ("project", "pitfall-pers"), ("personal", "pitfall-pers"),
                     ("project", "missing-card"), ("personal", "missing-card")]


def test_stop_without_correction_records_nothing(env):
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "记住：日志在 C:\\logs 下面"), ("assistant", "好")])
    load_hook("stop_hook").handle(payload(transcript, env))
    assert events.read(kind="correction") == []


def test_stop_survives_event_failure(env, monkeypatch):
    _fail_events(monkeypatch)
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "怎么配置代理"), ("assistant", "改 settings"),
                                  ("user", "不对，不是这个文件"), ("assistant", "抱歉")])
    out = load_hook("stop_hook").handle(payload(transcript, env))
    assert "followup_message" in out

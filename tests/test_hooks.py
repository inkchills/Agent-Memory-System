import importlib.util
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from factory import put_card, write_transcript
from memlib import inbox, recall, store

HOOKS = Path(__file__).resolve().parents[1] / "scripts" / "hooks"


def load_hook(name):
    spec = importlib.util.spec_from_file_location(name, HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def payload(transcript, env, conversation="c1"):
    return {"status": "completed", "loop_count": 0, "transcript_path": str(transcript),
            "conversation_id": conversation, "workspace_roots": [str(env.project)]}


def test_signal_triggers_one_followup_then_queues(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    turns = [("user", "密钥放在 C:\\keys\\openai.env，记住"), ("assistant", "好的")]
    write_transcript(transcript, turns)
    out = hook.handle(payload(transcript, env))
    assert out["followup_message"].startswith("[memory]")

    turns += [("user", out["followup_message"]), ("assistant", "无需记忆")]
    write_transcript(transcript, turns)
    assert hook.handle(payload(transcript, env)) == {}

    turns += [("user", "继续"), ("assistant", "好")]
    write_transcript(transcript, turns)
    assert hook.handle(payload(transcript, env)) == {}
    assert [e["transcript"] for e in inbox.entries()] == [str(transcript)]


def test_short_plain_session_not_queued(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "你好"), ("assistant", "你好")])
    assert hook.handle(payload(transcript, env)) == {}
    assert inbox.entries() == []


def test_non_completed_status_ignored(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "记住这个")])
    assert hook.handle({**payload(transcript, env), "status": "aborted"}) == {}


def test_correction_flags_cards_hit_in_conversation(env):
    hook = load_hook("stop_hook")
    personal = store.get_layer("personal", env.project)
    transcript = env.tmp / "t.jsonl"
    turns = [("user", "PowerShell 乱码怎么办"), ("assistant", "先设 UTF8")]
    write_transcript(transcript, turns)
    card = put_card(personal)
    recall.record_usage([recall.Hit(card, personal, 1)])
    write_transcript(transcript, turns + [("user", "不对，还是乱码"), ("assistant", "抱歉")])
    out = hook.handle(payload(transcript, env))
    assert "followup_message" in out
    assert store.find_card(personal, card.id, "cards").meta["needs_review"] is True


def test_repeated_correction_on_flagged_card_counts_subject(env):
    from memlib import clock, evaluate, events

    hook = load_hook("stop_hook")
    personal = store.get_layer("personal", env.project)
    card = put_card(personal)
    for conversation in ("c1", "c2"):
        transcript = env.tmp / f"{conversation}.jsonl"
        turns = [("user", "PowerShell 乱码怎么办"), ("assistant", "先设 UTF8")]
        write_transcript(transcript, turns)
        recall.record_usage([recall.Hit(card, personal, 1)])
        write_transcript(transcript, turns + [("user", "不对，还是乱码"), ("assistant", "抱歉")])
        hook.handle(payload(transcript, env, conversation))
    first, second = events.read(kind="correction")
    assert (first["hit"], first["flagged"]) == ([card.id], [card.id])
    assert (second["hit"], second["flagged"]) == ([card.id], [])
    assert first["subjects"] == second["subjects"] == ["powershell.output-encoding"]
    assert evaluate.corrections(clock.now())["repeated_subjects"] == ["powershell.output-encoding"]


def test_stop_main_is_ascii_and_never_raises(env):
    script = HOOKS / "stop_hook.py"
    broken = subprocess.run([sys.executable, str(script)], input=b"not json", capture_output=True)
    assert broken.returncode == 0 and broken.stdout == b"{}"
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "记住：日志在 C:\\logs 下面")])
    real = subprocess.run([sys.executable, str(script)], input=json.dumps(payload(transcript, env)).encode(), capture_output=True)
    text = real.stdout.decode("ascii")
    assert json.loads(text)["followup_message"].startswith("[memory]")


def test_session_start_injects_note_and_pinned(env):
    personal = store.get_layer("personal", env.project)
    put_card(personal, pinned=True)
    out = load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    assert "memctl.py" in out["additional_context"]
    assert "[pitfall]" in out["additional_context"]


@pytest.mark.parametrize("name", ["stop_hook", "session_start_hook"])
def test_hook_survives_missing_memlib(env, name):
    orphan = env.tmp / "orphan" / "hooks"
    orphan.mkdir(parents=True)
    shutil.copy(HOOKS / f"{name}.py", orphan)
    result = subprocess.run([sys.executable, str(orphan / f"{name}.py")], input=b"{}", capture_output=True)
    assert result.returncode == 0 and result.stdout == b"{}"
    assert "memlib" in (env.personal / "hook-errors.jsonl").read_text(encoding="utf-8")


@pytest.mark.parametrize("state", ["[1,2]", '{"c1": {}}', '{"c1": 5}', "\xff\xfe broken"])
def test_stop_tolerates_corrupt_state(env, state):
    (env.personal / "hook-state.json").write_bytes(state.encode("latin-1"))
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "记住：日志在 C:\\logs 下面")])
    out = load_hook("stop_hook").handle(payload(transcript, env))
    assert out["followup_message"].startswith("[memory]")
    saved = json.loads((env.personal / "hook-state.json").read_text(encoding="utf-8"))
    assert saved["c1"]["pending"] is True and "ts" in saved["c1"]
    assert list(env.personal.glob("*.tmp")) == []


def test_stop_keeps_followup_when_state_save_fails(env, monkeypatch):
    def locked(src, dst):
        raise PermissionError("hook-state.json is locked")

    monkeypatch.setattr(inbox.os, "replace", locked)
    monkeypatch.setattr(inbox.time, "sleep", lambda seconds: None)
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "记住：日志在 C:\\logs 下面")])
    out = load_hook("stop_hook").handle(payload(transcript, env))
    assert out["followup_message"].startswith("[memory]")
    assert "hook-state.json is locked" in (env.personal / "hook-errors.jsonl").read_text(encoding="utf-8")
    assert list(env.personal.glob("*.tmp")) == []


def _start_followup(hook, env, transcript):
    turns = [("user", "PowerShell 乱码怎么办"), ("assistant", "先设 UTF8"),
             ("user", "记住：先设 UTF8"), ("assistant", "好的")]
    write_transcript(transcript, turns)
    out = hook.handle(payload(transcript, env))
    assert out["followup_message"].startswith("[memory]")
    return turns + [("user", out["followup_message"])]


def test_completed_followup_reply_does_not_retrigger(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    turns = _start_followup(hook, env, transcript)
    write_transcript(transcript, turns + [("assistant", "无需记忆。日志在哪个目录不确定，先不记。")])
    assert hook.handle(payload(transcript, env)) == {}
    assert inbox.load_hook_state()["c1"]["pending"] is False


def test_followup_message_uses_shared_prefix(env):
    from memlib import signals

    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    turns = _start_followup(hook, env, transcript)
    assert turns[-1][1].startswith(signals.FOLLOWUP_PREFIX)


def test_lost_state_after_answered_followup_does_not_retrigger(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    turns = _start_followup(hook, env, transcript) + [("assistant", "已写候选卡")]
    (env.personal / "hook-state.json").unlink()
    write_transcript(transcript, turns)
    assert hook.handle(payload(transcript, env)) == {}


def test_new_signal_after_aborted_followup_triggers(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    turns = _start_followup(hook, env, transcript) + [("assistant", "正在写候选卡")]
    write_transcript(transcript, turns)
    assert hook.handle({**payload(transcript, env), "status": "aborted"}) == {}
    assert inbox.load_hook_state()["c1"]["pending"] is True

    turns += [("user", "记住：日志在 E:\\debug\\bin"), ("assistant", "好")]
    write_transcript(transcript, turns)
    out = hook.handle(payload(transcript, env))
    assert out["followup_message"].startswith("[memory]")
    assert f"remember@L{len(turns) - 1}" in out["followup_message"]


def test_correction_after_aborted_followup_flags_cards(env):
    hook = load_hook("stop_hook")
    personal = store.get_layer("personal", env.project)
    transcript = env.tmp / "t.jsonl"
    turns = _start_followup(hook, env, transcript) + [("assistant", "正在写候选卡")]
    write_transcript(transcript, turns)
    assert hook.handle({**payload(transcript, env), "status": "aborted"}) == {}

    card = put_card(personal)
    recall.record_usage([recall.Hit(card, personal, 1)])
    write_transcript(transcript, turns + [("user", "不对，还是乱码"), ("assistant", "抱歉")])
    out = hook.handle(payload(transcript, env))
    assert "followup_message" in out
    assert store.find_card(personal, card.id, "cards").meta["needs_review"] is True


@pytest.mark.parametrize("name", ["stop_hook", "session_start_hook"])
def test_hook_reports_missing_pyyaml(env, name):
    skill = env.tmp / "skill"
    scripts = skill / "scripts"
    (scripts / "hooks").mkdir(parents=True)
    (scripts / "memlib").mkdir()
    (scripts / "memlib" / "__init__.py").write_text(
        "raise ModuleNotFoundError(\"No module named 'yaml'\", name='yaml')\n", encoding="utf-8")
    shutil.copy(HOOKS / f"{name}.py", scripts / "hooks")
    result = subprocess.run([sys.executable, str(scripts / "hooks" / f"{name}.py")], input=b"{}", capture_output=True)
    assert result.returncode == 0 and result.stdout == b"{}"
    lines = (env.personal / "hook-errors.jsonl").read_text(encoding="utf-8").splitlines()
    error = json.loads(lines[-1])["error"]
    assert error.startswith(f"missing dependency PyYAML: run python -m pip install -r {skill / 'requirements.txt'}")


def test_session_start_prunes_stale_hook_state(env):
    state = {"old": {"last_line": 1, "ts": "2026-10-01T00:00:00"},
             "nots": {"last_line": 1},
             "bad": {"last_line": 1, "ts": "yesterday"},
             "junk": 5,
             "fresh": {"last_line": 1, "ts": "2026-12-03T12:00:00"}}
    (env.personal / "hook-state.json").write_text(json.dumps(state), encoding="utf-8")
    load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    assert list(inbox.load_hook_state()) == ["fresh"]


def test_session_start_injects_even_if_prune_fails(env, monkeypatch):
    def boom(today):
        raise RuntimeError("prune broke")

    monkeypatch.setattr(inbox, "prune", boom)
    monkeypatch.setattr(inbox, "prune_hook_state", boom)
    out = load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    assert "memctl.py" in out["additional_context"]


def test_session_start_falls_back_to_usage_note(env, monkeypatch):
    from memlib import hot

    def boom(cwd, today):
        raise RuntimeError("render broke")

    monkeypatch.setattr(hot, "render", boom)
    out = load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    assert out == {"additional_context": hot.USAGE_NOTE.format(memctl=hot.memctl_path())}
    assert "render broke" in (env.personal / "hook-errors.jsonl").read_text(encoding="utf-8")


def test_session_start_skips_pinned_location_without_path(env):
    personal = store.get_layer("personal", env.project)
    put_card(personal, pinned=True)
    put_card(personal, id="loc-nopath", type="location", subject="logs.dir", kind="log",
             origin="user-directed", pinned=True, body="日志目录。")
    out = load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    assert "[pitfall]" in out["additional_context"]


def test_correction_ignores_cards_recalled_before_conversation(env):
    personal = store.get_layer("personal", env.project)
    card = put_card(personal)
    recall.record_usage([recall.Hit(card, personal, 1)])
    time.sleep(1.1)
    transcript = env.tmp / "late.jsonl"
    write_transcript(transcript, [("user", "PowerShell 乱码怎么办"), ("assistant", "先设 UTF8"),
                                  ("user", "不对，还是乱码"), ("assistant", "抱歉")])
    out = load_hook("stop_hook").handle(payload(transcript, env))
    assert "followup_message" in out
    assert store.find_card(personal, card.id, "cards").meta["needs_review"] is False


def test_session_start_main_is_ascii_and_never_raises(env):
    script = HOOKS / "session_start_hook.py"
    broken = subprocess.run([sys.executable, str(script)], input=b"not json", capture_output=True)
    assert broken.returncode == 0 and broken.stdout == b"{}"
    stdin = json.dumps({"workspace_roots": [str(env.project)]}).encode()
    real = subprocess.run([sys.executable, str(script)], input=stdin, capture_output=True)
    assert real.returncode == 0
    assert "memctl.py" in json.loads(real.stdout.decode("ascii"))["additional_context"]

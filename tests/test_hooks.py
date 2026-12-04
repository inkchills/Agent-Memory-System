import importlib.util
import json
import subprocess
import sys
from pathlib import Path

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

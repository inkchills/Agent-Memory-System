import pytest

from factory import write_transcript
from memlib import signals


def detect(tmp_path, turns):
    path = tmp_path / "t.jsonl"
    write_transcript(path, turns)
    return signals.detect(signals.read_turns(path))


def test_read_turns_extracts_user_query(tmp_path):
    path = tmp_path / "t.jsonl"
    write_transcript(path, [("user", "你好"), ("assistant", "在")])
    assert [(t.line, t.role, t.text) for t in signals.read_turns(path)] == [(1, "user", "你好"), (2, "assistant", "在")]


@pytest.mark.parametrize(
    "text, signal",
    [
        ("记住，以后都用 UTF8", "remember"),
        ("不对，不是这样", "correction"),
        (r"密钥放在 C:\keys\openai.env", "directed"),
    ],
)
def test_user_signals(tmp_path, text, signal):
    found = detect(tmp_path, [("user", text)])
    assert signal in found.hits and found.should_distill


def test_assistant_asking_location(tmp_path):
    found = detect(tmp_path, [("user", "帮我部署"), ("assistant", "配置文件放在哪？")])
    assert found.hits["asked_location"] == [2]


def test_memory_followup_is_ignored(tmp_path):
    found = detect(tmp_path, [("user", "[memory] 本轮对话里有可能值得记住的内容")])
    assert found.hits == {} and found.user_turns == 0


def test_plain_chat_has_no_trigger(tmp_path):
    found = detect(tmp_path, [("user", "帮我看下这段代码"), ("assistant", "好的")])
    assert not found.should_distill and found.user_turns == 1
    assert "user_turns=1" in found.summary()

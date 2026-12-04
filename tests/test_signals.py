import json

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
        ("密钥放在 E:/keys/openai.env", "directed"),
        ("日志在 ./logs/app.log 里", "directed"),
    ],
)
def test_user_signals(tmp_path, text, signal):
    found = detect(tmp_path, [("user", text)])
    assert signal in found.hits and found.should_distill


def test_path_without_direction_word_is_not_directed(tmp_path):
    found = detect(tmp_path, [("user", "E:/keys/openai.env")])
    assert "directed" not in found.hits


@pytest.mark.parametrize(
    "text",
    ["文档在 https://example.com/docs 里看", "接口在 http://example.com/api/v1 上", "放在 HTTPS://Example.com/x"],
)
def test_url_is_not_directed(tmp_path, text):
    assert "directed" not in detect(tmp_path, [("user", text)]).hits


def test_read_turns_skips_noise_lines(tmp_path):
    path = tmp_path / "t.jsonl"
    lines = [
        "[1,2]",
        json.dumps({"type": "turn_ended", "status": "success"}),
        json.dumps({"role": "user", "message": {"content": [{"type": "text", "text": "<user_query>\n问\n</user_query>"}]}}, ensure_ascii=False),
        json.dumps({"role": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Shell", "input": {}},
            {"type": "text", "text": None},
            {"type": "text", "text": "答"},
        ]}}, ensure_ascii=False),
        json.dumps({"role": "assistant", "message": "oops"}),
        "not json",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert [(t.line, t.role, t.text.strip()) for t in signals.read_turns(path)] == [(3, "user", "问"), (4, "assistant", "答")]


def test_assistant_asking_location(tmp_path):
    found = detect(tmp_path, [("user", "帮我部署"), ("assistant", "配置文件放在哪？")])
    assert found.hits["asked_location"] == [2]


def test_memory_followup_is_ignored(tmp_path):
    found = detect(tmp_path, [("user", "[memory] 本轮对话里有可能值得记住的内容")])
    assert found.hits == {} and found.user_turns == 0


def test_user_text_tagged_memory_is_not_a_followup(tmp_path):
    found = detect(tmp_path, [("user", "[memory] 记住：日志在 C:\\logs 下面")])
    assert "remember" in found.hits and found.user_turns == 1


@pytest.mark.parametrize("text, expected", [
    (signals.FOLLOWUP_PREFIX + "里有内容", True),
    ("x" * 290 + signals.FOLLOWUP_PREFIX, False),
    ("x" * 280 + signals.FOLLOWUP_PREFIX, True),
])
def test_followup_prefix_within_300_chars(text, expected):
    assert signals.is_memory_followup(signals.Turn(1, "user", text)) is expected
    assert not signals.is_memory_followup(signals.Turn(1, "assistant", text))


def test_plain_chat_has_no_trigger(tmp_path):
    found = detect(tmp_path, [("user", "帮我看下这段代码"), ("assistant", "好的")])
    assert not found.should_distill and found.user_turns == 1
    assert "user_turns=1" in found.summary()

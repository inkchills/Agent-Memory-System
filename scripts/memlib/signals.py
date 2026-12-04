"""Transcript parsing and memory-signal detection for the stop hook."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

REMEMBER_RE = re.compile(r"记住|记一下|以后都|以后(请|要|别)|别再|下次|(?i:\bremember\b|\bfrom now on\b)")
CORRECTION_RE = re.compile(r"不对|不是这样|错了|搞错|不是这个|(?i:\bthat'?s wrong\b|\bnot what i\b)")
PATH_RE = re.compile(r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\.{1,2}[\\/]|~[\\/]|\\\\|/(?:etc|home|usr|opt|var|Users)/)\S+")
DIRECT_RE = re.compile(r"找|在|放|存|路径|位置|目录|(?i:\bwhere\b|\bpath\b|\blocated\b)")
ASK_LOCATION_RE = re.compile(r"在哪|哪个(路径|目录|文件夹|位置)|路径是什么|(?i:where (is|are|can i find|do you keep))")
QUERY_RE = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.S)
FOLLOWUP_PREFIX = "[memory] 本轮对话"
TRIGGERS = ("remember", "correction", "directed", "asked_location")
MIN_TURNS_TO_QUEUE = 2


@dataclass
class Turn:
    line: int
    role: str
    text: str


@dataclass
class Signals:
    hits: dict[str, list[int]]
    user_turns: int

    @property
    def should_distill(self) -> bool:
        return any(self.hits.get(name) for name in TRIGGERS)

    def summary(self) -> str:
        parts = [f"{name}@" + ",".join(f"L{n}" for n in lines) for name, lines in self.hits.items()]
        parts.append(f"user_turns={self.user_turns}")
        return "; ".join(parts)


def is_memory_followup(turn: Turn) -> bool:
    return turn.role == "user" and FOLLOWUP_PREFIX in turn.text[:300]


def read_turns(path: Path) -> list[Turn]:
    turns = []
    with Path(path).open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            role = record.get("role")
            if role not in ("user", "assistant"):
                continue
            message = record.get("message")
            content = (message if isinstance(message, dict) else {}).get("content") or []
            if not isinstance(content, list):
                continue
            text = "\n".join(c.get("text") or "" for c in content if isinstance(c, dict) and c.get("type") == "text")
            if role == "user":
                match = QUERY_RE.search(text)
                text = match.group(1) if match else text
            if text.strip():
                turns.append(Turn(number, role, text))
    return turns


def detect(turns: list[Turn]) -> Signals:
    hits: dict[str, list[int]] = {name: [] for name in TRIGGERS}
    user_turns = 0
    for turn in turns:
        if is_memory_followup(turn):
            continue
        if turn.role == "user":
            user_turns += 1
            if REMEMBER_RE.search(turn.text):
                hits["remember"].append(turn.line)
            if CORRECTION_RE.search(turn.text):
                hits["correction"].append(turn.line)
            if PATH_RE.search(turn.text) and DIRECT_RE.search(turn.text):
                hits["directed"].append(turn.line)
        elif ASK_LOCATION_RE.search(turn.text):
            hits["asked_location"].append(turn.line)
    return Signals({name: lines for name, lines in hits.items() if lines}, user_turns)

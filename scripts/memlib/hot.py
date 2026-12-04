"""Always-on context: the usage note plus a small hot set of cards."""
from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

from . import cards as C
from . import clock, recall, store

HOT_BUDGET = 300
INJECT_TARGET = 450
HOT_WINDOW_DAYS = 30
HOT_HEADER = "常用记忆："
USAGE_NOTE = (
    "[memory] 有一个长期记忆系统。遇到下列情况先检索再动手：要找文件、密钥或配置；"
    "要跑依赖环境的命令；在陌生项目里开始任务；准备问用户“X 在哪 / X 怎么做”。\n"
    "检索：python \"{memctl}\" recall <关键词…>（加 --full 看整张卡和证据）。\n"
    "记忆里的密钥只给路径，不要把值复制进代码、日志或聊天。"
)


def estimate_tokens(text: str) -> int:
    wide = sum(1 for ch in text if ord(ch) > 0x2E7F)
    return wide + math.ceil((len(text) - wide) / 4)


def memctl_path() -> Path:
    return Path(__file__).resolve().parent.parent / "memctl.py"


def _active_unique(cwd: Path, today: date) -> list[C.Card]:
    seen: set[str] = set()
    result = []
    for layer in store.layers(cwd):
        for card in store.list_cards(layer):
            subject = card.meta.get("subject")
            if recall.is_active(card, today) and subject not in seen:
                seen.add(subject)
                result.append(card)
    return result


def _cost(card: C.Card) -> int:
    return estimate_tokens(recall.format_line(card)) + 1


def build(cwd: Path, today: date, budget: int = HOT_BUDGET) -> list[str]:
    cards = _active_unique(cwd, today)
    counts = recall.usage_counts(clock.now() - timedelta(days=HOT_WINDOW_DAYS))
    pinned = [c for c in cards if c.meta.get("pinned")]
    frequent = sorted((c for c in cards if not c.meta.get("pinned") and counts[c.id]), key=lambda c: counts[c.id], reverse=True)
    lines, used = [], 0
    for card in pinned + frequent:
        cost = _cost(card)
        if used + cost > budget:
            continue
        lines.append(recall.format_line(card))
        used += cost
    return lines


def pinned_tokens(cwd: Path, today: date) -> int:
    return sum(_cost(c) for c in _active_unique(cwd, today) if c.meta.get("pinned"))


def render(cwd: Path, today: date) -> str:
    note = USAGE_NOTE.format(memctl=memctl_path())
    pending = sum(len(store.list_cards(layer, "candidates")) for layer in store.layers(cwd))
    reminder = f"（有 {pending} 张候选记忆待确认，用户空闲时可提醒运行 /memory-system review）" if pending else ""
    # estimate_tokens is subadditive, and build() charges each line its "\n- " separator, so the
    # pieces' estimates bound the whole text's.
    others = estimate_tokens(note) + estimate_tokens("\n" + HOT_HEADER) + (estimate_tokens("\n" + reminder) if reminder else 0)
    lines = build(cwd, today, budget=max(0, min(HOT_BUDGET, INJECT_TARGET - others)))
    parts = [note]
    if lines:
        parts.append(HOT_HEADER + "\n" + "\n".join(f"- {line}" for line in lines))
    if reminder:
        parts.append(reminder)
    return "\n".join(parts)


def count_hot_lines(text: str) -> int:
    lines = text.splitlines()
    if HOT_HEADER not in lines:
        return 0
    count = 0
    for line in lines[lines.index(HOT_HEADER) + 1:]:
        if not line.startswith("- "):
            break
        count += 1
    return count

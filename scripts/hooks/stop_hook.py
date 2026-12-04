#!/usr/bin/env python3
"""Cursor stop hook: distill memory on strong signals, otherwise queue the transcript."""
import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SKILL_DIR = Path(__file__).resolve().parents[2]
SKILL_PATH = SKILL_DIR / "SKILL.md"
PYYAML_HINT = f"missing dependency PyYAML: run python -m pip install -r {SKILL_DIR / 'requirements.txt'}"
FOLLOWUP = (
    "[memory] 本轮对话里有可能值得长期记住的内容（信号：{summary}；聊天记录：{transcript}）。"
    "请读取 {skill}，按其中“即时提炼”一节处理：只写候选卡；符合自动通道的指路卡、事实卡用 publish --auto 发布；"
    "其余候选卡留给用户审核。如果都不值得记，只回复“无需记忆”。"
)


def handle(payload: dict) -> dict:
    from memlib import clock, events, inbox, lifecycle, recall, signals, store

    if payload.get("status") != "completed":
        return {}
    transcript = payload.get("transcript_path")
    if not transcript or not Path(transcript).is_file():
        return {}
    conversation = payload.get("conversation_id") or transcript
    roots = payload.get("workspace_roots") or []
    cwd = Path(roots[0]) if roots else Path.home()
    state = inbox.load_hook_state()
    entry = state.get(conversation)
    entry = entry if isinstance(entry, dict) else {}
    last_line = entry.get("last_line", 0)
    last_line = last_line if isinstance(last_line, int) else 0
    turns = signals.read_turns(Path(transcript))
    fresh = [t for t in turns if t.line > last_line]
    if entry.get("pending", False):
        fresh = _after_last_followup(fresh, signals)
    pending = False
    response: dict = {}
    found = signals.detect(_without_followups(fresh, signals))
    if found.hits.get("correction"):
        st = Path(transcript).stat()
        started = datetime.fromtimestamp(getattr(st, "st_birthtime", st.st_ctime)).replace(microsecond=0)
        hit = sorted(recall.hit_ids_since(started))
        flagged = lifecycle.flag_review(hit, cwd, f"user correction in {conversation}")
        events.record("correction", conversation=conversation, hit=hit, flagged=flagged, subjects=_subjects(hit, cwd, store))
    if found.should_distill:
        pending = True
        response = {"followup_message": FOLLOWUP.format(summary=found.summary(), transcript=transcript, skill=SKILL_PATH)}
    else:
        overall = signals.detect(_without_followups(turns, signals))
        if overall.user_turns >= signals.MIN_TURNS_TO_QUEUE:
            inbox.add(transcript, conversation, overall.summary())
    state[conversation] = {"last_line": max((t.line for t in turns), default=last_line), "pending": pending, "ts": clock.now_iso()}
    try:
        inbox.save_hook_state(state)
    except Exception:  # losing the state costs at most a repeated follow-up; losing the response loses the memory
        _log_error("stop")
    return response


def _subjects(card_ids: list, cwd: Path, store) -> list:
    subjects = []
    try:
        layers = store.layers(cwd)
        for card_id in card_ids:
            for layer in layers:
                card = store.find_card(layer, card_id, "cards")
                if card is not None:
                    if card.meta.get("subject") not in subjects:
                        subjects.append(card.meta.get("subject"))
                    break
    except Exception:  # a missing subject must not cost the session its follow-up
        _log_error("stop")
    return subjects


def _after_last_followup(turns: list, signals) -> list:
    """Turns after the last recorded follow-up; all of them if the follow-up never got recorded."""
    marks = [i for i, turn in enumerate(turns) if signals.is_memory_followup(turn)]
    return turns[marks[-1]:] if marks else turns


def _without_followups(turns: list, signals) -> list:
    """Drop follow-up turns and the assistant replies to them."""
    kept, replying = [], False
    for turn in turns:
        if signals.is_memory_followup(turn):
            replying = True
        elif turn.role == "user":
            replying = False
            kept.append(turn)
        elif not replying:
            kept.append(turn)
    return kept


def _log_error(hook: str) -> None:
    try:
        root = Path(os.environ.get("MEMORY_HOME") or Path.home() / ".cursor" / "memory")
        root.mkdir(parents=True, exist_ok=True)
        error = traceback.format_exc()
        exc = sys.exc_info()[1]
        if isinstance(exc, ModuleNotFoundError) and exc.name == "yaml":
            error = f"{PYYAML_HINT}\n{error}"
        record = {"ts": datetime.now().replace(microsecond=0).isoformat(), "hook": hook, "error": error}
        with (root / "hook-errors.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        out = handle(json.loads(raw or "{}"))
    except Exception:  # a broken hook must never block the agent
        _log_error("stop")
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))


if __name__ == "__main__":
    main()

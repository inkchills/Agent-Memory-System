#!/usr/bin/env python3
"""Cursor stop hook: distill memory on strong signals, otherwise queue the transcript."""
import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from memlib import inbox, lifecycle, recall, signals, store  # noqa: E402

STATE_FILE = "hook-state.json"
SKILL_PATH = Path(__file__).resolve().parents[2] / "SKILL.md"
FOLLOWUP = (
    "[memory] 本轮对话里有可能值得长期记住的内容（信号：{summary}；聊天记录：{transcript}）。"
    "请读取 {skill}，按其中“即时提炼”一节处理：只写候选卡；符合自动通道的指路卡、事实卡用 publish --auto 发布；"
    "其余候选卡留给用户审核。如果都不值得记，只回复“无需记忆”。"
)


def _load_state(root: Path) -> dict:
    path = root / STATE_FILE
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save_state(root: Path, state: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / STATE_FILE).write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def handle(payload: dict) -> dict:
    if payload.get("status") != "completed":
        return {}
    transcript = payload.get("transcript_path")
    if not transcript or not Path(transcript).is_file():
        return {}
    conversation = payload.get("conversation_id") or transcript
    roots = payload.get("workspace_roots") or []
    cwd = Path(roots[0]) if roots else Path.home()
    root = store.personal_root()
    state = _load_state(root)
    entry = state.get(conversation, {"last_line": 0, "pending": False})
    turns = signals.read_turns(Path(transcript))
    fresh = [t for t in turns if t.line > entry["last_line"]]
    entry["last_line"] = max((t.line for t in turns), default=entry["last_line"])
    response: dict = {}
    if entry.get("pending"):
        entry["pending"] = False
    else:
        found = signals.detect(fresh)
        if found.hits.get("correction"):
            started = datetime.fromtimestamp(Path(transcript).stat().st_ctime).replace(microsecond=0)
            lifecycle.flag_review(recall.hit_ids_since(started), cwd, f"user correction in {conversation}")
        if found.should_distill:
            entry["pending"] = True
            response = {"followup_message": FOLLOWUP.format(summary=found.summary(), transcript=transcript, skill=SKILL_PATH)}
        else:
            overall = signals.detect(turns)
            if overall.user_turns >= signals.MIN_TURNS_TO_QUEUE:
                inbox.add(transcript, conversation, overall.summary())
    state[conversation] = entry
    _save_state(root, state)
    return response


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        out = handle(json.loads(raw or "{}"))
    except Exception:  # a broken hook must never block the agent
        try:
            store.append_log(store.personal_root(), "hook-errors.jsonl", {"hook": "stop", "error": traceback.format_exc()})
        except Exception:
            pass
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))


if __name__ == "__main__":
    main()

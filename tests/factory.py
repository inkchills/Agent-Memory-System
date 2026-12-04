import json
from datetime import date

import yaml

DEFAULT_BODY = "在 PowerShell 输出中文前先设 UTF8，否则会乱码。"


def card_text(body=DEFAULT_BODY, **meta):
    base = {
        "id": "pitfall-ps-utf8",
        "type": "pitfall",
        "scope": "global",
        "subject": "powershell.output-encoding",
        "triggers": ["powershell", "乱码"],
        "status": "candidate",
        "confidence": "high",
        "evidence": [{"source": "transcript:abc#L1-L2", "excerpt": "记住先设 UTF8"}],
        "created": "2026-12-01",
    }
    base.update(meta)
    front = yaml.safe_dump(base, allow_unicode=True, sort_keys=False)
    return f"---\n{front}---\n{body}\n"


def put_card(layer, sub="cards", body=DEFAULT_BODY, **meta):
    from memlib import cards as C
    from memlib import store

    meta.setdefault("status", "published" if sub == "cards" else "candidate")
    card = C.parse(card_text(body=body, **meta))
    C.apply_defaults(card.meta, date(2026, 12, 4))
    store.write_card(layer, card, sub)
    return card


def write_transcript(path, turns):
    with path.open("w", encoding="utf-8") as handle:
        for role, text in turns:
            if role == "user":
                text = f"<timestamp>x</timestamp>\n<user_query>\n{text}\n</user_query>"
            record = {"role": role, "message": {"content": [{"type": "text", "text": text}]}}
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

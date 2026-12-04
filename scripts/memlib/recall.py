"""Keyword and scope retrieval across layers, rendered as one compact line per card."""
from __future__ import annotations

import fnmatch
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from . import cards as C
from . import store

USAGE_LOG = "usage.jsonl"
DEFAULT_LIMIT = 8
SPECIFICITY = {"global": 0, "project": 1}


@dataclass
class Hit:
    card: C.Card
    layer: store.Layer
    score: int


def is_active(card: C.Card, today: date) -> bool:
    meta = card.meta
    if meta.get("status") != "published" or meta.get("confidence") == "low":
        return False
    review_after = C.as_date(meta.get("review_after"))
    return not (review_after and review_after + timedelta(days=C.OVERDUE_GRACE_DAYS) < today)


def _specificity(scope: str) -> int:
    return SPECIFICITY.get(scope, 2)


def _relative(path: str | None, layer: store.Layer) -> str | None:
    if path is None or layer.project_root is None:
        return None
    try:
        return Path(path).resolve().relative_to(layer.project_root.resolve()).as_posix()
    except ValueError:
        return None


def _scope_ok(scope: str, path: str | None, rel_path: str | None) -> bool:
    if scope in SPECIFICITY or path is None:
        return True
    return rel_path is not None and fnmatch.fnmatch(rel_path, scope)


def _score(card: C.Card, keywords: list[str]) -> int:
    meta = card.meta
    triggers = [str(t).lower() for t in meta.get("triggers") or [] if t]
    subject = str(meta.get("subject", "")).lower()
    text = " ".join([card.body, str(meta.get("path") or ""), str(meta.get("value") or "")]).lower()
    score = 0
    for keyword in keywords:
        k = keyword.lower()
        if any(k in t or t in k for t in triggers):
            score += 2
        if k in subject:
            score += 2
        if k in text:
            score += 1
    return score


class Usage(NamedTuple):
    id: str
    ts: datetime
    project: str | None


def read_usage() -> list[Usage]:
    entries = []
    for entry in store.read_log(store.personal_root(), USAGE_LOG):
        try:
            ts = datetime.fromisoformat(entry["ts"])
            card_id = str(entry["id"])
        except (KeyError, TypeError, ValueError):
            continue
        project = entry.get("project")
        if ts.tzinfo is None:
            entries.append(Usage(card_id, ts, project if isinstance(project, str) and project else None))
    return entries


def usage_counts(since: datetime) -> Counter:
    counts: Counter = Counter()
    for usage in read_usage():
        if usage.ts >= since:
            counts[usage.id] += 1
    return counts


def hit_ids_since(since: datetime) -> set[str]:
    return set(usage_counts(since))


def _last_hits() -> dict[str, datetime]:
    last: dict[str, datetime] = {}
    for usage in read_usage():
        if usage.id not in last or usage.ts > last[usage.id]:
            last[usage.id] = usage.ts
    return last


def search(keywords: list[str], cwd: Path, today: date, path: str | None = None, limit: int = DEFAULT_LIMIT) -> list[Hit]:
    winners: dict[str, tuple[tuple[int, int], C.Card, store.Layer]] = {}
    for layer in store.layers(cwd):
        rel = _relative(path, layer)
        for card in store.list_cards(layer):
            scope = str(card.meta["scope"])
            if not is_active(card, today) or not _scope_ok(scope, path, rel):
                continue
            rank = (1 if layer.name == "project" else 0, _specificity(scope))
            subject = card.meta["subject"]
            if subject not in winners or rank > winners[subject][0]:
                winners[subject] = (rank, card, layer)
    hits = []
    for _, card, layer in winners.values():
        score = _score(card, keywords)
        if score > 0:
            hits.append(Hit(card, layer, score))
    last = _last_hits()
    hits.sort(key=lambda h: (h.score, _specificity(str(h.card.meta["scope"])), last.get(h.card.id, datetime.min)), reverse=True)
    return hits[:limit]


def record_usage(hits: list[Hit]) -> None:
    root = store.personal_root()
    for hit in hits:
        project = str(hit.layer.project_root) if hit.layer.project_root else None
        store.append_log(root, USAGE_LOG, {"id": hit.card.id, "layer": hit.layer.name, "project": project})


def format_line(card: C.Card) -> str:
    meta = card.meta
    if meta.get("type") == "location":
        return f"{meta['subject']} → {meta['path']}"
    if meta.get("type") == "fact" and meta.get("value") is not None:
        return f"[fact] {meta['subject']} = {meta['value']}"
    return f"[{meta.get('type')}] {C.first_sentence(card.body)}"

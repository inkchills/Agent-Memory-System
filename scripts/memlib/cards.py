"""Card model: parse, serialize, defaults and schema validation."""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

TYPES = ("preference", "procedure", "pitfall", "fact", "decision", "location")
STATUSES = ("candidate", "published", "superseded", "retired", "stale")
CONFIDENCES = ("high", "medium", "low")
LOCATION_KINDS = ("secret", "config", "log", "data", "docs", "tool")
ORIGINS = ("user-directed", "agent-found")
REVIEW_DAYS = {"preference": 180, "procedure": 90, "pitfall": 90, "fact": 60}
OVERDUE_GRACE_DAYS = 30
REQUIRED = ("id", "type", "scope", "subject", "triggers", "status", "confidence", "evidence", "created")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
FRONT_MATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.S)
SENTENCE_END_RE = re.compile(r"[。！？!?]+|\.(?=\s|$)")


class CardError(Exception):
    pass


@dataclass
class Card:
    meta: dict
    body: str
    path: Path | None = None

    @property
    def id(self) -> str:
        return str(self.meta.get("id", ""))


def parse(text: str, path: Path | None = None) -> Card:
    match = FRONT_MATTER_RE.match(text.lstrip("\ufeff"))
    if not match:
        raise CardError("card must start with YAML front matter between --- lines")
    meta = yaml.safe_load(match.group(1)) or {}
    if not isinstance(meta, dict):
        raise CardError("front matter must be a mapping")
    return Card(meta=meta, body=match.group(2).strip(), path=path)


def dump(card: Card) -> str:
    front = yaml.safe_dump(card.meta, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{front}\n---\n{card.body.strip()}\n"


def load(path: Path) -> Card:
    return parse(path.read_text(encoding="utf-8"), path)


def as_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def excerpt_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def apply_defaults(meta: dict, today: date) -> dict:
    meta.setdefault("status", "candidate")
    meta.setdefault("confidence", "medium")
    meta.setdefault("pinned", False)
    meta.setdefault("publish_mode", "manual")
    meta.setdefault("supersedes", [])
    meta.setdefault("superseded_by", None)
    meta.setdefault("needs_review", False)
    meta.setdefault("created", today)
    meta.setdefault("last_verified", meta["created"])
    if "review_after" not in meta:
        days = REVIEW_DAYS.get(meta.get("type"))
        meta["review_after"] = as_date(meta["created"]) + timedelta(days=days) if days else None
    for evidence in meta.get("evidence") or []:
        if isinstance(evidence, dict) and evidence.get("excerpt") and not evidence.get("sha"):
            evidence["sha"] = excerpt_sha(str(evidence["excerpt"]))
    return meta


def validate_schema(card: Card) -> list[str]:
    meta = card.meta
    errors = [f"missing field: {key}" for key in REQUIRED if meta.get(key) in (None, "", [])]
    if errors:
        return errors
    if not ID_RE.fullmatch(str(meta["id"])):
        errors.append(f"invalid id: {meta['id']}")
    supersedes = meta.get("supersedes") or []
    if not isinstance(supersedes, list):
        errors.append("supersedes must be a list of card ids")
    else:
        errors.extend(f"invalid supersedes id: {old!r}" for old in supersedes if not isinstance(old, str) or not ID_RE.fullmatch(old))
    if meta["type"] not in TYPES:
        errors.append(f"invalid type: {meta['type']}")
    if meta["status"] not in STATUSES:
        errors.append(f"invalid status: {meta['status']}")
    if meta["confidence"] not in CONFIDENCES:
        errors.append(f"invalid confidence: {meta['confidence']}")
    if not isinstance(meta["triggers"], list) or not all(isinstance(t, str) and t for t in meta["triggers"]):
        errors.append("triggers must be a list of non-empty strings")
    evidence = meta["evidence"]
    if not isinstance(evidence, list) or not all(isinstance(e, dict) and e.get("source") and e.get("excerpt") for e in evidence):
        errors.append("evidence entries need source and excerpt")
    if meta["type"] == "location":
        if not meta.get("path"):
            errors.append("location card needs path")
        if meta.get("kind") not in LOCATION_KINDS:
            errors.append(f"location kind must be one of {', '.join(LOCATION_KINDS)}")
        if meta.get("origin") not in ORIGINS:
            errors.append(f"location origin must be one of {', '.join(ORIGINS)}")
    if meta["type"] == "fact" and meta.get("verify") is not None:
        verify = meta["verify"]
        if not isinstance(verify, dict) or not verify.get("cmd") or not verify.get("expect") or meta.get("value") is None:
            errors.append("fact verify needs cmd, expect and value")
    if not card.body.strip():
        errors.append("empty body")
    return errors


def layer_for_scope(scope: str) -> str:
    return "personal" if scope == "global" else "project"


def _flatten(body: str) -> str:
    return " ".join(body.split())


def sentence_count(body: str) -> int:
    return len([part for part in SENTENCE_END_RE.split(_flatten(body)) if part.strip()])


def first_sentence(body: str, limit: int = 80) -> str:
    text = _flatten(body)
    match = SENTENCE_END_RE.search(text)
    sentence = text[: match.end()] if match else text
    return sentence if len(sentence) <= limit else sentence[: limit - 1] + "…"


def expand_path(value) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(value))))

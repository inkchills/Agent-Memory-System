"""Publish-time hard checks shared by the manual and auto channels."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import yaml

from . import cards as C
from . import safety, store

AUTO_TYPES = ("location", "fact")
MAX_SENTENCES = 5
PATH_LIKE_RE = re.compile(r"^(~[\\/]|[A-Za-z]:[\\/]|/)\S+$")
CODE_SPAN_RE = re.compile(r"`([^`]+)`")
WILDCARD_RE = re.compile(r"[*?\[]")


@dataclass
class GateResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _fixed_prefix(glob: str) -> str:
    match = WILDCARD_RE.search(glob)
    return glob[: match.start()] if match else glob


def scope_overlaps(a: str, b: str) -> bool:
    if a == b or "global" in (a, b) or "project" in (a, b):
        return True
    prefix_a, prefix_b = _fixed_prefix(a), _fixed_prefix(b)
    return prefix_a.startswith(prefix_b) or prefix_b.startswith(prefix_a)


def find_conflicts(card: C.Card, layer: store.Layer) -> list[str]:
    superseded = set(card.meta.get("supersedes") or [])
    return [
        other.id
        for other in store.list_cards(layer)
        if other.id != card.id
        and other.meta.get("status") == "published"
        and other.meta.get("subject") == card.meta["subject"]
        and scope_overlaps(str(other.meta.get("scope")), str(card.meta["scope"]))
        and other.id not in superseded
    ]


def _check_fact(meta: dict, errors: list[str]) -> None:
    try:
        output = safety.run_verify(str(meta["verify"]["cmd"]))
    except (safety.VerifyRejected, safety.VerifyFailed) as exc:
        errors.append(f"verify failed: {exc}")
        return
    if output != str(meta["value"]):
        errors.append(f"verify output {output!r} does not equal value {meta['value']!r}")
        return
    try:
        matched = re.search(str(meta["verify"]["expect"]), output)
    except re.error as exc:
        errors.append(f"invalid verify expect regex: {exc}")
        return
    if not matched:
        errors.append(f"verify output {output!r} does not match expect {meta['verify']['expect']!r}")


def check(card: C.Card, layer: store.Layer, auto: bool = False) -> GateResult:
    result = GateResult(errors=C.validate_schema(card))
    if result.errors:
        return result
    meta, errors = card.meta, result.errors
    expected = C.layer_for_scope(str(meta["scope"]))
    if expected != layer.name:
        errors.append(f"scope {meta['scope']} belongs to the {expected} layer")
    for evidence in meta["evidence"]:
        if evidence.get("sha") != C.excerpt_sha(str(evidence["excerpt"])):
            errors.append(f"evidence sha mismatch: {evidence['source']}")
    secrets = safety.scan_secrets(C.dump(card))
    if secrets:
        errors.append("possible secret value in card: " + ", ".join(secrets))
    sentences = C.sentence_count(card.body)
    if sentences > MAX_SENTENCES:
        errors.append(f"body has {sentences} sentences; at most {MAX_SENTENCES} allowed")
    conflicts = find_conflicts(card, layer)
    if conflicts:
        errors.append("conflicts with published cards (declare supersedes): " + ", ".join(conflicts))
    for old in meta.get("supersedes") or []:
        try:
            found = store.find_card(layer, old, "cards")
        except (C.CardError, yaml.YAMLError, UnicodeDecodeError):
            errors.append(f"supersedes unreadable card: {old}")
            continue
        if found is None:
            errors.append(f"supersedes unknown card: {old}")
    if meta["type"] == "location":
        if meta["kind"] == "secret" and layer.name != "personal":
            errors.append("secret locations may only live in the personal layer")
        if not C.expand_path(meta["path"]).exists():
            errors.append(f"path does not exist: {meta['path']}")
    if meta["type"] == "fact":
        if meta.get("value") is not None and not isinstance(meta["value"], str):
            errors.append("fact value must be a quoted string")
        elif meta.get("verify"):
            _check_fact(meta, errors)
    if auto:
        if meta["type"] not in AUTO_TYPES:
            errors.append(f"type {meta['type']} cannot be auto-published")
        elif meta["type"] == "fact" and not meta.get("verify"):
            errors.append("auto-published facts need verify")
    if meta["type"] in ("procedure", "pitfall"):
        for span in CODE_SPAN_RE.findall(card.body):
            if PATH_LIKE_RE.match(span) and not C.expand_path(span).exists():
                result.warnings.append(f"referenced path not found: {span}")
    return result

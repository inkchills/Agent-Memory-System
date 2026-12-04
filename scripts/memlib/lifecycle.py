"""State transitions for cards. All writes to cards/, candidates/ and archive/ go through here."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from . import cards as C
from . import gate, hot, safety, store


class LifecycleError(Exception):
    pass


FINGERPRINT_FIELDS = ("type", "scope", "subject", "value", "path", "verify")


def _content_sha(card: C.Card) -> str:
    content = {field: card.meta.get(field) for field in FINGERPRINT_FIELDS}
    content["body"] = card.body.strip()
    return C.excerpt_sha(json.dumps(content, sort_keys=True, ensure_ascii=False, default=str))


def _legacy_body_sha(card: C.Card) -> str:
    """Fingerprint written by reject entries that predate content_sha."""
    return C.excerpt_sha(card.body.strip())


def _was_rejected(layer: store.Layer, card: C.Card) -> bool:
    content_sha, body_sha = _content_sha(card), _legacy_body_sha(card)
    for e in store.read_log(layer.root, "audit.jsonl"):
        if e.get("action") != "reject" or e.get("subject") != card.meta["subject"]:
            continue
        if "content_sha" in e:
            if e["content_sha"] == content_sha:
                return True
        elif e.get("body_sha") == body_sha:
            return True
    return False


def _locate(card_id: str, cwd: Path, sub: str) -> tuple[store.Layer, C.Card]:
    for layer in store.layers(cwd):
        card = store.find_card(layer, card_id, sub)
        if card is not None:
            return layer, card
    raise LifecycleError(f"no {sub[:-1]} with id {card_id}")


def _review_after(card_type: str, today: date) -> date | None:
    days = C.REVIEW_DAYS.get(card_type)
    return today + timedelta(days=days) if days else None


def add_candidate(text: str, cwd: Path, today: date) -> tuple[store.Layer, C.Card]:
    card = C.parse(text)
    C.apply_defaults(card.meta, today)
    card.meta["status"] = "candidate"
    errors = C.validate_schema(card)
    if errors:
        raise LifecycleError("; ".join(errors))
    secrets = safety.scan_secrets(C.dump(card))
    if secrets:
        raise LifecycleError("possible secret value in card: " + ", ".join(secrets))
    if card.meta["type"] == "location" and card.meta["kind"] == "secret" and card.meta["scope"] != "global":
        raise LifecycleError("secret locations may only live in the personal layer")
    layer = store.get_layer(C.layer_for_scope(str(card.meta["scope"])), cwd)
    if any(store.id_exists(other, card.id) for other in store.layers(cwd)):
        raise LifecycleError(f"id already exists: {card.id}")
    if _was_rejected(layer, card):
        raise LifecycleError(f"identical content for {card.meta['subject']} was rejected before")
    store.write_card(layer, card, "candidates")
    store.audit(layer, "candidate", card.id, subject=card.meta["subject"])
    store.git_commit(layer, f"memctl: candidate {card.id}")
    return layer, card


def _adopt_dead_locations(layer: store.Layer, card: C.Card) -> None:
    """A new location replaces same-subject locations whose path is gone or already stale."""
    supersedes = list(card.meta.get("supersedes") or [])
    for other in store.list_cards(layer):
        if other.id == card.id or other.id in supersedes or other.meta.get("subject") != card.meta["subject"]:
            continue
        if other.meta.get("type") != "location" or other.meta.get("status") not in ("published", "stale"):
            continue
        if not gate.scope_overlaps(str(other.meta.get("scope")), str(card.meta["scope"])):
            continue
        path = other.meta.get("path")
        if other.meta.get("status") == "stale" or (path and not C.expand_path(path).exists()):
            supersedes.append(other.id)
    card.meta["supersedes"] = supersedes


def _archive(layer: store.Layer, card_id: str, status: str, **updates) -> None:
    card = store.find_card(layer, card_id, "cards")
    if card is None:
        raise LifecycleError(f"no card with id {card_id}")
    card.meta["status"] = status
    card.meta.update(updates)
    store.write_card(layer, card, "archive")
    store.remove_card(layer, card_id, "cards")
    store.audit(layer, status, card_id, **updates)


def publish(card_id: str, cwd: Path, today: date, auto: bool = False) -> gate.GateResult:
    layer, card = _locate(card_id, cwd, "candidates")
    if store.find_card(layer, card_id, "cards") is not None:
        raise LifecycleError(f"id already published: {card_id}")
    if card.meta.get("type") == "location":
        _adopt_dead_locations(layer, card)
    result = gate.check(card, layer, auto=auto)
    if not result.ok:
        return result
    meta = card.meta
    meta["supersedes"] = list(dict.fromkeys(meta.get("supersedes") or []))
    meta["status"] = "published"
    meta["publish_mode"] = "auto" if auto else "manual"
    meta["last_verified"] = today
    meta["review_after"] = _review_after(meta["type"], today)
    store.write_card(layer, card, "cards")
    store.remove_card(layer, card_id, "candidates")
    for old_id in meta.get("supersedes") or []:
        _archive(layer, old_id, "superseded", superseded_by=card_id)
    store.audit(layer, "publish", card_id, mode=meta["publish_mode"], subject=meta["subject"])
    store.git_commit(layer, f"memctl: publish {card_id}")
    return result


def reject(card_id: str, reason: str, cwd: Path) -> None:
    layer, card = _locate(card_id, cwd, "candidates")
    store.audit(layer, "reject", card_id, subject=card.meta["subject"], content_sha=_content_sha(card), reason=reason)
    store.remove_card(layer, card_id, "candidates")
    store.git_commit(layer, f"memctl: reject {card_id}")


def supersede(old_id: str, new_id: str, cwd: Path, today: date) -> gate.GateResult:
    layer, card = _locate(new_id, cwd, "candidates")
    if store.find_card(layer, old_id, "cards") is None:
        raise LifecycleError(f"{old_id} is not a published card in the {layer.name} layer")
    original = card.meta.get("supersedes")
    supersedes = list(original or [])
    if old_id not in supersedes:
        supersedes.append(old_id)
    card.meta["supersedes"] = supersedes
    store.write_card(layer, card, "candidates")
    result = publish(new_id, cwd, today)
    if not result.ok:
        card.meta["supersedes"] = original
        store.write_card(layer, card, "candidates")
    return result


def retire(card_id: str, cwd: Path) -> None:
    layer, _ = _locate(card_id, cwd, "cards")
    _archive(layer, card_id, "retired")
    store.git_commit(layer, f"memctl: retire {card_id}")


def set_pinned(card_id: str, cwd: Path, today: date, on: bool) -> None:
    layer, card = _locate(card_id, cwd, "cards")
    card.meta["pinned"] = on
    store.write_card(layer, card, "cards")
    if on and hot.pinned_tokens(cwd, today) > hot.HOT_BUDGET:
        card.meta["pinned"] = False
        store.write_card(layer, card, "cards")
        raise LifecycleError(f"pinned cards would exceed the {hot.HOT_BUDGET}-token hot budget; unpin one first")
    action = "pin" if on else "unpin"
    store.audit(layer, action, card_id)
    store.git_commit(layer, f"memctl: {action} {card_id}")


def renew(card_id: str, cwd: Path, today: date) -> None:
    layer, card = _locate(card_id, cwd, "cards")
    card.meta["last_verified"] = today
    card.meta["review_after"] = _review_after(card.meta["type"], today)
    card.meta["needs_review"] = False
    store.write_card(layer, card, "cards")
    store.audit(layer, "renew", card_id)
    store.git_commit(layer, f"memctl: renew {card_id}")


def demote(card_id: str, cwd: Path) -> str:
    layer, card = _locate(card_id, cwd, "cards")
    order = list(C.CONFIDENCES)
    current = card.meta.get("confidence", "medium")
    lowered = order[min(order.index(current) + 1, len(order) - 1)]
    card.meta["confidence"] = lowered
    card.meta["needs_review"] = False
    store.write_card(layer, card, "cards")
    store.audit(layer, "demote", card_id, confidence=lowered)
    store.git_commit(layer, f"memctl: demote {card_id}")
    return lowered


def flag_review(card_ids, cwd: Path, reason: str) -> list[str]:
    flagged = []
    touched: dict[Path, tuple[store.Layer, list[str]]] = {}
    for card_id in sorted(card_ids):
        try:
            layer, card = _locate(card_id, cwd, "cards")
        except (LifecycleError, store.StoreError):
            continue
        if card.meta.get("needs_review"):
            continue
        card.meta["needs_review"] = True
        store.write_card(layer, card, "cards")
        store.audit(layer, "flag", card_id, reason=reason)
        flagged.append(card_id)
        touched.setdefault(layer.root, (layer, []))[1].append(card_id)
    for layer, ids in touched.values():
        store.git_commit(layer, f"memctl: flag {', '.join(ids)}")
    return flagged


def mark_stale(layer: store.Layer, card: C.Card, reason: str) -> None:
    card.meta["status"] = "stale"
    store.write_card(layer, card, "cards")
    store.audit(layer, "stale", card.id, reason=reason)
    store.git_commit(layer, f"memctl: stale {card.id}")

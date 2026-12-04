from datetime import date

import pytest

from factory import card_text
from memlib import cards as C

TODAY = date(2026, 12, 4)


def test_parse_dump_roundtrip():
    card = C.parse(card_text())
    again = C.parse(C.dump(card))
    assert again.meta == card.meta
    assert again.body == card.body
    assert again.id == "pitfall-ps-utf8"


def test_parse_rejects_missing_front_matter():
    with pytest.raises(C.CardError):
        C.parse("no front matter")


def test_apply_defaults_fills_review_and_sha():
    card = C.parse(card_text(created="2026-12-01"))
    C.apply_defaults(card.meta, TODAY)
    assert card.meta["review_after"] == date(2027, 3, 1)
    assert card.meta["evidence"][0]["sha"] == C.excerpt_sha("记住先设 UTF8")
    assert card.meta["pinned"] is False
    assert card.meta["needs_review"] is False


def test_location_has_no_review_after():
    card = C.parse(card_text(type="location", path="~/x", kind="config", origin="user-directed"))
    C.apply_defaults(card.meta, TODAY)
    assert card.meta["review_after"] is None


def test_validate_schema_ok():
    card = C.parse(card_text())
    C.apply_defaults(card.meta, TODAY)
    assert C.validate_schema(card) == []


@pytest.mark.parametrize(
    "override, message",
    [
        ({"id": "Bad ID"}, "invalid id"),
        ({"type": "rumor"}, "invalid type"),
        ({"evidence": []}, "missing field: evidence"),
        ({"type": "location"}, "location card needs path"),
        ({"type": "fact", "verify": {"cmd": "node --version"}}, "fact verify needs"),
    ],
)
def test_validate_schema_errors(override, message):
    card = C.parse(card_text(**override))
    C.apply_defaults(card.meta, TODAY)
    assert any(message in error for error in C.validate_schema(card))


@pytest.mark.parametrize("bad", ["../x", "C:/x", "a/b", "abc\n"])
def test_validate_schema_rejects_unsafe_ids(bad):
    card = C.parse(card_text())
    C.apply_defaults(card.meta, TODAY)
    card.meta["id"] = bad
    assert any(error.startswith("invalid id") for error in C.validate_schema(card))
    card.meta["id"] = "pitfall-ps-utf8"
    card.meta["supersedes"] = ["pitfall-old", bad]
    assert C.validate_schema(card) == [f"invalid supersedes id: {bad!r}"]


def test_sentence_helpers():
    body = "先设 UTF8。再运行 node v20.19.5 的脚本。Done. 最后检查！"
    assert C.sentence_count(body) == 4
    assert C.first_sentence(body) == "先设 UTF8。"
    assert C.first_sentence("长" * 100).endswith("…")
    assert len(C.first_sentence("长" * 100)) == 80


def test_layer_for_scope():
    assert C.layer_for_scope("global") == "personal"
    assert C.layer_for_scope("project") == "project"
    assert C.layer_for_scope("src/api/**") == "project"

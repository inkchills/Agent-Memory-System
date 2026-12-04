import pytest

from factory import card_text
from memlib import cards as C
from memlib import store


def test_layers_project_first(env):
    assert [layer.name for layer in store.layers(env.project)] == ["project", "personal"]
    nested = env.project / "src" / "deep"
    nested.mkdir(parents=True)
    assert store.layers(nested)[0].project_root == env.project.resolve()


def test_no_project_layer_outside_projects(env):
    other = env.tmp / "elsewhere"
    other.mkdir()
    assert [layer.name for layer in store.layers(other)] == ["personal"]
    with pytest.raises(store.StoreError):
        store.get_layer("project", other)


def test_personal_memory_is_never_a_project(env):
    home = env.personal.parent.parent
    assert [layer.name for layer in store.layers(home)] == ["personal"]


def test_write_find_remove_card(env):
    layer = store.get_layer("personal", env.project)
    card = C.parse(card_text())
    store.write_card(layer, card, "candidates")
    assert store.find_card(layer, card.id, "candidates").meta["subject"] == "powershell.output-encoding"
    assert store.id_exists(layer, card.id)
    store.remove_card(layer, card.id, "candidates")
    assert not store.id_exists(layer, card.id)


def test_list_cards_collects_broken_files(env):
    layer = store.get_layer("personal", env.project)
    (layer.dir("cards") / "broken.md").write_text("not a card", encoding="utf-8")
    errors = []
    assert store.list_cards(layer, errors=errors) == []
    assert errors and "broken.md" in errors[0]


def test_logs_append_read_write(env):
    store.append_log(env.personal, "audit.jsonl", {"action": "x", "note": "中文"})
    entries = store.read_log(env.personal, "audit.jsonl")
    assert entries[-1]["note"] == "中文" and "ts" in entries[-1]
    store.write_log(env.personal, "audit.jsonl", [])
    assert store.read_log(env.personal, "audit.jsonl") == []

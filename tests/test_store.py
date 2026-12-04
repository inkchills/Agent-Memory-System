import shutil
import subprocess
from pathlib import Path

import pytest

from factory import card_text, put_card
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


def test_list_cards_collects_non_utf8_files(env):
    layer = store.get_layer("personal", env.project)
    (layer.dir("cards") / "gbk.md").write_bytes("中文".encode("gbk"))
    errors = []
    assert store.list_cards(layer, errors=errors) == []
    assert errors and "gbk.md" in errors[0]


def _fake_run(returncode=0, stdout="", stderr=""):
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)
    return run


def _git_layer(env):
    layer = store.get_layer("personal", env.project)
    (layer.root / ".git").mkdir()
    return layer


def test_git_commit_warns_on_failure(env, monkeypatch, capsys):
    monkeypatch.setattr(store.subprocess, "run", _fake_run(1, stderr="fatal: boom\nmore"))
    layer = _git_layer(env)
    store.git_commit(layer, "msg")
    err = capsys.readouterr().err
    assert err.strip() == f"warning: git commit failed in {layer.root}: fatal: boom"


def test_git_commit_nothing_to_commit_is_silent(env, monkeypatch, capsys):
    monkeypatch.setattr(store.subprocess, "run", _fake_run(1, stdout="nothing to commit, working tree clean"))
    store.git_commit(_git_layer(env), "msg")
    assert capsys.readouterr().err == ""


def test_missing_git_only_warns(env, monkeypatch, capsys):
    def run(args, **kwargs):
        raise FileNotFoundError("git")
    monkeypatch.setattr(store.subprocess, "run", run)
    root = env.tmp / "fresh"
    store.init_layer(root, git=True)
    assert f"warning: git not found; {root} is not versioned" in capsys.readouterr().err
    layer = _git_layer(env)
    store.git_commit(layer, "msg")
    assert f"warning: git not found; {layer.root} is not versioned" in capsys.readouterr().err


def test_logs_append_read_write(env):
    store.append_log(env.personal, "audit.jsonl", {"action": "x", "note": "中文"})
    entries = store.read_log(env.personal, "audit.jsonl")
    assert entries[-1]["note"] == "中文" and "ts" in entries[-1]
    store.write_log(env.personal, "audit.jsonl", [])
    assert store.read_log(env.personal, "audit.jsonl") == []


def test_read_log_keeps_only_objects(env):
    lines = ["[1, 2]", '"text"', "5", "null", '{"action": "x"}']
    (env.personal / "audit.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert store.read_log(env.personal, "audit.jsonl") == [{"action": "x"}]


BAD_IDS = ["../x", "C:/x", "a/b", "abc\n"]


@pytest.mark.parametrize("bad", BAD_IDS)
def test_store_rejects_invalid_ids(env, bad):
    layer = store.get_layer("personal", env.project)
    with pytest.raises(store.StoreError, match="invalid card id"):
        store.find_card(layer, bad, "cards")
    with pytest.raises(store.StoreError, match="invalid card id"):
        store.remove_card(layer, bad, "cards")
    with pytest.raises(store.StoreError, match="invalid card id"):
        store.id_exists(layer, bad)
    with pytest.raises(store.StoreError, match="invalid card id"):
        store.write_card(layer, C.Card(meta={"id": bad}, body="x"), "cards")


def test_list_cards_skips_schema_invalid_cards(env):
    layer = store.get_layer("personal", env.project)
    put_card(layer)
    broken = put_card(layer, id="pitfall-broken", subject="broken")
    del broken.meta["scope"]
    store.write_card(layer, broken, "cards")
    errors = []
    assert [c.id for c in store.list_cards(layer, errors=errors)] == ["pitfall-ps-utf8"]
    assert errors == ["pitfall-broken.md: missing field: scope"]


def test_init_layer_with_git_ignores_logs_and_state(env, monkeypatch):
    monkeypatch.setattr(store.subprocess, "run", _fake_run())
    root = env.tmp / "fresh"
    store.init_layer(root, git=True)
    ignored = (root / ".gitignore").read_text(encoding="utf-8").split()
    assert ignored == ["usage.jsonl", "inbox.jsonl", "hook-state.json", "hook-state.json.tmp",
                       "hook-state.json.*.tmp", "hook-errors.jsonl", "events.jsonl", "eval-baseline.json"]


def test_eval_corpus_gitignore_covers_store_ignores():
    path = Path(__file__).resolve().parent / "eval" / "personal" / ".gitignore"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [name for name in store.GIT_IGNORED if name not in lines] == []


def test_init_layer_appends_missing_ignores_to_existing_gitignore(env, monkeypatch):
    monkeypatch.setattr(store.subprocess, "run", _fake_run())
    root = env.tmp / "fresh"
    root.mkdir()
    (root / ".gitignore").write_text("custom\ninbox.jsonl\nusage.jsonl", encoding="utf-8")
    store.init_layer(root, git=True)
    lines = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines[:3] == ["custom", "inbox.jsonl", "usage.jsonl"]
    assert lines[3:] == [name for name in store.GIT_IGNORED if name not in ("inbox.jsonl", "usage.jsonl")]
    store.init_layer(root, git=True)
    assert (root / ".gitignore").read_text(encoding="utf-8").splitlines() == lines
    store.init_layer(env.tmp / "plain", git=False)
    assert not (env.tmp / "plain" / ".gitignore").exists()


def test_init_layer_untracks_ignored_files_in_existing_repo(env, monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(store.subprocess, "run", run)
    root = env.tmp / "old"
    (root / ".git").mkdir(parents=True)
    store.init_layer(root, git=True)
    assert calls == [["git", "-C", str(root), "rm", "-r", "--cached", "--ignore-unmatch", "-q", name]
                     for name in store.GIT_IGNORED]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_init_layer_migrates_real_repo(env):
    root = env.tmp / "old"
    root.mkdir()
    git = ["git", "-C", str(root)]
    subprocess.run([*git, "init", "-q"], check=True)
    (root / ".gitignore").write_text("usage.jsonl\n", encoding="utf-8")
    (root / "events.jsonl").write_text("{}\n", encoding="utf-8")
    (root / "keep.md").write_text("x\n", encoding="utf-8")
    subprocess.run([*git, "add", "-A"], check=True)
    store.init_layer(root, git=True)
    tracked = subprocess.run([*git, "ls-files"], capture_output=True, text=True, check=True).stdout.split()
    assert "events.jsonl" not in tracked and "keep.md" in tracked
    assert (root / "events.jsonl").exists()


def test_init_layer_warns_when_untracking_fails(env, monkeypatch, capsys):
    monkeypatch.setattr(store.subprocess, "run", _fake_run(128, stderr="fatal: not a git repository\nmore"))
    root = env.tmp / "old"
    (root / ".git").mkdir(parents=True)
    store.init_layer(root, git=True)
    err = capsys.readouterr().err
    assert f"warning: git rm --cached failed in {root}: fatal: not a git repository" in err


def test_init_layer_fresh_repo_skips_untracking(env, monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(store.subprocess, "run", run)
    root = env.tmp / "fresh"
    store.init_layer(root, git=True)
    assert calls == [["git", "init", "-q", str(root)]]

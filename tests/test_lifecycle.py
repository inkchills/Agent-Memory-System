from datetime import date

import pytest

from factory import card_text, put_card
from memlib import lifecycle, store

TODAY = date(2026, 12, 4)


def personal(env):
    return store.get_layer("personal", env.project)


def test_add_candidate_routes_by_scope(env):
    layer, card = lifecycle.add_candidate(card_text(), env.project, TODAY)
    assert layer.name == "personal" and store.find_card(layer, card.id, "candidates")
    text = card_text(id="proc-build", type="procedure", scope="project", subject="build.cmd")
    layer, _ = lifecycle.add_candidate(text, env.project, TODAY)
    assert layer.name == "project"


def test_add_candidate_duplicate_id(env):
    lifecycle.add_candidate(card_text(), env.project, TODAY)
    with pytest.raises(lifecycle.LifecycleError, match="already exists"):
        lifecycle.add_candidate(card_text(), env.project, TODAY)


def test_add_candidate_rejects_published_id(env):
    put_card(personal(env))
    with pytest.raises(lifecycle.LifecycleError, match="already exists"):
        lifecycle.add_candidate(card_text(), env.project, TODAY)


def test_publish_rejects_already_published_id(env):
    put_card(personal(env))
    put_card(personal(env), sub="candidates")
    with pytest.raises(lifecycle.LifecycleError, match="already published"):
        lifecycle.publish("pitfall-ps-utf8", env.project, TODAY)
    assert store.find_card(personal(env), "pitfall-ps-utf8", "candidates") is not None


def test_publish_moves_card(env):
    lifecycle.add_candidate(card_text(), env.project, TODAY)
    assert lifecycle.publish("pitfall-ps-utf8", env.project, TODAY).ok
    card = store.find_card(personal(env), "pitfall-ps-utf8", "cards")
    assert card.meta["status"] == "published"
    assert card.meta["publish_mode"] == "manual"
    assert card.meta["review_after"] == date(2027, 3, 4)
    assert store.find_card(personal(env), "pitfall-ps-utf8", "candidates") is None
    assert store.read_log(personal(env).root, "audit.jsonl")[-1]["action"] == "publish"


def test_publish_failure_keeps_candidate(env):
    lifecycle.add_candidate(card_text(body="一。二。三。四。五。六。"), env.project, TODAY)
    result = lifecycle.publish("pitfall-ps-utf8", env.project, TODAY)
    assert not result.ok
    assert store.find_card(personal(env), "pitfall-ps-utf8", "candidates") is not None


def test_supersede_archives_old(env):
    lifecycle.add_candidate(card_text(), env.project, TODAY)
    lifecycle.publish("pitfall-ps-utf8", env.project, TODAY)
    lifecycle.add_candidate(card_text(id="pitfall-ps-utf8-v2", body="改用 chcp 65001。"), env.project, TODAY)
    assert lifecycle.supersede("pitfall-ps-utf8", "pitfall-ps-utf8-v2", env.project, TODAY).ok
    old = store.find_card(personal(env), "pitfall-ps-utf8", "archive")
    assert old.meta["status"] == "superseded" and old.meta["superseded_by"] == "pitfall-ps-utf8-v2"


def test_location_replaces_dead_path_but_not_live_one(env, tmp_path):
    old_path, new_path = tmp_path / "old.env", tmp_path / "new.env"
    old_path.write_text("x", encoding="utf-8")
    new_path.write_text("x", encoding="utf-8")
    loc = dict(type="location", subject="secret.openai", kind="secret", origin="user-directed")
    put_card(personal(env), id="loc-old", path=str(old_path), body="旧位置。", **loc)
    lifecycle.add_candidate(card_text(id="loc-new", path=str(new_path), body="新位置。", **loc), env.project, TODAY)
    blocked = lifecycle.publish("loc-new", env.project, TODAY, auto=True)
    assert not blocked.ok and any("conflicts" in e for e in blocked.errors)
    assert store.find_card(personal(env), "loc-new", "candidates") is not None
    old_path.unlink()
    assert lifecycle.publish("loc-new", env.project, TODAY, auto=True).ok
    assert store.find_card(personal(env), "loc-old", "archive").meta["superseded_by"] == "loc-new"


def test_reject_blocks_identical_readd(env):
    lifecycle.add_candidate(card_text(), env.project, TODAY)
    lifecycle.reject("pitfall-ps-utf8", "一次性问题", env.project)
    assert store.find_card(personal(env), "pitfall-ps-utf8", "candidates") is None
    with pytest.raises(lifecycle.LifecycleError, match="rejected before"):
        lifecycle.add_candidate(card_text(), env.project, TODAY)


FACT = dict(type="fact", subject="node.version", verify={"cmd": "node --version", "expect": "^v20\\."})


def test_reject_allows_readd_with_changed_value(env):
    lifecycle.add_candidate(card_text(id="fact-node", value="v20.1.0", body="Node 版本。", **FACT), env.project, TODAY)
    lifecycle.reject("fact-node", "value 不对", env.project)
    text = card_text(id="fact-node-v2", value="v20.19.5", body="Node 版本。", **FACT)
    layer, _ = lifecycle.add_candidate(text, env.project, TODAY)
    assert store.find_card(layer, "fact-node-v2", "candidates") is not None


def test_reject_blocks_identical_content_with_new_id(env):
    lifecycle.add_candidate(card_text(id="fact-node", value="v20.1.0", body="Node 版本。", **FACT), env.project, TODAY)
    lifecycle.reject("fact-node", "不需要", env.project)
    assert "content_sha" in store.read_log(personal(env).root, "audit.jsonl")[-1]
    with pytest.raises(lifecycle.LifecycleError, match="rejected before"):
        lifecycle.add_candidate(card_text(id="fact-node-v2", value="v20.1.0", body="Node 版本。", **FACT), env.project, TODAY)


def test_legacy_body_sha_rejection_still_blocks(env):
    from memlib import cards as C

    sha = C.excerpt_sha(card_text().split("---\n", 2)[2].strip())
    store.audit(personal(env), "reject", "old-id", subject="powershell.output-encoding", body_sha=sha, reason="旧记录")
    with pytest.raises(lifecycle.LifecycleError, match="rejected before"):
        lifecycle.add_candidate(card_text(id="pitfall-ps-utf8-v2", confidence="low"), env.project, TODAY)


def test_retire(env):
    put_card(personal(env))
    lifecycle.retire("pitfall-ps-utf8", env.project)
    assert store.find_card(personal(env), "pitfall-ps-utf8", "archive").meta["status"] == "retired"
    assert store.find_card(personal(env), "pitfall-ps-utf8", "cards") is None


def test_pin_budget(env):
    for i in range(4):
        put_card(personal(env), id=f"pin-card-{i}", subject=f"s{i}", body="长" * 100 + "。")
    for i in range(3):
        lifecycle.set_pinned(f"pin-card-{i}", env.project, TODAY, on=True)
    with pytest.raises(lifecycle.LifecycleError, match="budget"):
        lifecycle.set_pinned("pin-card-3", env.project, TODAY, on=True)
    assert store.find_card(personal(env), "pin-card-3", "cards").meta["pinned"] is False


def test_renew_and_demote(env):
    put_card(personal(env), needs_review=True)
    lifecycle.renew("pitfall-ps-utf8", env.project, TODAY)
    card = store.find_card(personal(env), "pitfall-ps-utf8", "cards")
    assert card.meta["review_after"] == date(2027, 3, 4) and card.meta["needs_review"] is False
    assert lifecycle.demote("pitfall-ps-utf8", env.project) == "medium"
    assert lifecycle.demote("pitfall-ps-utf8", env.project) == "low"


def test_flag_review_and_mark_stale(env):
    card = put_card(personal(env))
    assert lifecycle.flag_review(["pitfall-ps-utf8", "unknown-id"], env.project, "test") == ["pitfall-ps-utf8"]
    assert store.find_card(personal(env), card.id, "cards").meta["needs_review"] is True
    lifecycle.mark_stale(personal(env), store.find_card(personal(env), card.id, "cards"), "gone")
    assert store.find_card(personal(env), card.id, "cards").meta["status"] == "stale"


def project(env):
    return store.get_layer("project", env.project)


def test_flag_review_commits_once_per_layer(env, monkeypatch):
    commits = []
    monkeypatch.setattr(store, "git_commit", lambda layer, message: commits.append((layer.name, message)))
    put_card(personal(env), id="card-a", subject="a")
    put_card(personal(env), id="card-b", subject="b")
    put_card(project(env), id="card-c", type="procedure", scope="project", subject="c")
    assert lifecycle.flag_review(["card-c", "card-b", "card-a"], env.project, "test") == ["card-a", "card-b", "card-c"]
    assert sorted(commits) == [("personal", "memctl: flag card-a, card-b"), ("project", "memctl: flag card-c")]


def test_supersede_failure_restores_candidate(env):
    lifecycle.add_candidate(card_text(), env.project, TODAY)
    lifecycle.publish("pitfall-ps-utf8", env.project, TODAY)
    lifecycle.add_candidate(card_text(id="pitfall-ps-utf8-v2", body="一。二。三。四。五。六。"), env.project, TODAY)
    assert not lifecycle.supersede("pitfall-ps-utf8", "pitfall-ps-utf8-v2", env.project, TODAY).ok
    assert store.find_card(personal(env), "pitfall-ps-utf8-v2", "candidates").meta["supersedes"] == []


def test_add_candidate_rejects_id_in_other_layer(env):
    put_card(project(env), id="proc-build", type="procedure", scope="project", subject="build.cmd")
    with pytest.raises(lifecycle.LifecycleError, match="already exists"):
        lifecycle.add_candidate(card_text(id="proc-build"), env.project, TODAY)


def test_location_ignores_dead_path_in_disjoint_scope(env, tmp_path):
    new_path = tmp_path / "b.cfg"
    new_path.write_text("x", encoding="utf-8")
    loc = dict(type="location", subject="config.app", kind="config", origin="user-directed")
    put_card(project(env), id="loc-a", scope="src/a/**", path=str(tmp_path / "gone.cfg"), body="A 配置。", **loc)
    text = card_text(id="loc-b", scope="src/b/**", path=str(new_path), body="B 配置。", **loc)
    lifecycle.add_candidate(text, env.project, TODAY)
    assert lifecycle.publish("loc-b", env.project, TODAY, auto=True).ok
    assert store.find_card(project(env), "loc-a", "cards") is not None
    assert store.find_card(project(env), "loc-b", "cards").meta["supersedes"] == []


def test_publish_deduplicates_supersedes(env):
    lifecycle.add_candidate(card_text(), env.project, TODAY)
    lifecycle.publish("pitfall-ps-utf8", env.project, TODAY)
    text = card_text(id="pitfall-ps-utf8-v2", body="改用 chcp 65001。", supersedes=["pitfall-ps-utf8", "pitfall-ps-utf8"])
    lifecycle.add_candidate(text, env.project, TODAY)
    assert lifecycle.publish("pitfall-ps-utf8-v2", env.project, TODAY).ok
    assert store.find_card(personal(env), "pitfall-ps-utf8-v2", "cards").meta["supersedes"] == ["pitfall-ps-utf8"]
    assert store.find_card(personal(env), "pitfall-ps-utf8", "archive").meta["superseded_by"] == "pitfall-ps-utf8-v2"


def test_location_adopts_stale_card_with_live_path(env, tmp_path):
    old_path, new_path = tmp_path / "old.env", tmp_path / "new.env"
    old_path.write_text("x", encoding="utf-8")
    new_path.write_text("x", encoding="utf-8")
    loc = dict(type="location", subject="secret.openai", kind="secret", origin="user-directed")
    put_card(personal(env), id="loc-old", status="stale", path=str(old_path), body="旧位置。", **loc)
    lifecycle.add_candidate(card_text(id="loc-new", path=str(new_path), body="新位置。", **loc), env.project, TODAY)
    assert lifecycle.publish("loc-new", env.project, TODAY, auto=True).ok
    assert store.find_card(personal(env), "loc-old", "archive").meta["superseded_by"] == "loc-new"


def test_publish_refuses_traversal_supersedes(env):
    victim = env.personal.parent / "victim.md"
    victim.write_text(card_text(id="victim-card", subject="victim"), encoding="utf-8")
    put_card(personal(env), sub="candidates", supersedes=["../../victim"])
    result = lifecycle.publish("pitfall-ps-utf8", env.project, TODAY)
    assert not result.ok and "invalid supersedes id: '../../victim'" in result.errors
    assert victim.exists()
    assert store.find_card(personal(env), "pitfall-ps-utf8", "candidates") is not None


def test_add_candidate_refuses_traversal_supersedes(env):
    with pytest.raises(lifecycle.LifecycleError, match="invalid supersedes id"):
        lifecycle.add_candidate(card_text(supersedes=["../../victim"]), env.project, TODAY)


def test_add_candidate_refuses_secret_value(env):
    text = card_text(body="密钥是 sk-abcdefghijklmnopqrstuvwx，别外传。")
    with pytest.raises(lifecycle.LifecycleError, match="possible secret value in card"):
        lifecycle.add_candidate(text, env.project, TODAY)
    assert list(personal(env).dir("candidates").glob("*.md")) == []


def test_add_candidate_refuses_secret_location_outside_personal(env, tmp_path):
    loc = dict(id="loc-key", type="location", subject="secret.key", path=str(tmp_path / "k.env"),
               kind="secret", origin="user-directed", body="密钥文件。")
    for scope in ("project", "src/api/**"):
        with pytest.raises(lifecycle.LifecycleError, match="secret locations may only live in the personal layer"):
            lifecycle.add_candidate(card_text(scope=scope, **loc), env.project, TODAY)
    assert list(project(env).dir("candidates").glob("*.md")) == []
    layer, _ = lifecycle.add_candidate(card_text(scope="global", **loc), env.project, TODAY)
    assert layer.name == "personal"


def test_flag_review_skips_invalid_ids(env):
    put_card(personal(env))
    assert lifecycle.flag_review(["../x", "pitfall-ps-utf8"], env.project, "test") == ["pitfall-ps-utf8"]


def test_demote_clears_needs_review(env):
    put_card(personal(env), needs_review=True)
    lifecycle.demote("pitfall-ps-utf8", env.project)
    assert store.find_card(personal(env), "pitfall-ps-utf8", "cards").meta["needs_review"] is False

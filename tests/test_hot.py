from datetime import date

from factory import put_card
from memlib import hot, recall, store

TODAY = date(2026, 12, 4)


def test_estimate_tokens():
    assert hot.estimate_tokens("abcd") == 1
    assert hot.estimate_tokens("中文") == 2


def test_build_pinned_then_frequent(env):
    personal = store.get_layer("personal", env.project)
    put_card(personal, id="hot-pin", subject="s1", pinned=True, body="置顶的经验。")
    used = put_card(personal, id="hot-used", subject="s2", body="常用的经验。")
    put_card(personal, id="hot-idle", subject="s3", body="没人用的经验。")
    recall.record_usage([recall.Hit(used, personal, 1)])
    assert hot.build(env.project, TODAY) == ["[pitfall] 置顶的经验。", "[pitfall] 常用的经验。"]


def test_build_respects_budget(env):
    personal = store.get_layer("personal", env.project)
    for i in range(10):
        put_card(personal, id=f"hot-pin-{i:02d}", subject=f"s{i}", pinned=True, body="长" * 100 + "。")
    lines = hot.build(env.project, TODAY)
    assert lines
    assert sum(hot.estimate_tokens(line) + 1 for line in lines) <= hot.HOT_BUDGET


def test_render_stays_within_inject_target(env):
    personal = store.get_layer("personal", env.project)
    project = store.get_layer("project", env.project)
    for i in range(40):
        put_card(personal, id=f"hot-pin-{i:02d}", subject=f"s{i}", pinned=True, body="长" * 20 + "。")
    for i in range(30):
        put_card(personal, sub="candidates", id=f"cand-{i:02d}", subject=f"c{i}")
        put_card(project, sub="candidates", id=f"pcand-{i:02d}", subject=f"pc{i}", scope="project")
    text = hot.render(env.project, TODAY)
    assert "60 张候选记忆" in text and hot.count_hot_lines(text) > 0
    assert hot.estimate_tokens(text) <= hot.INJECT_TARGET == 450


def test_render_mentions_memctl_and_candidates(env):
    personal = store.get_layer("personal", env.project)
    put_card(personal, sub="candidates")
    text = hot.render(env.project, TODAY)
    assert str(hot.memctl_path()) in text
    assert "1 张候选记忆" in text
    assert hot.estimate_tokens(hot.USAGE_NOTE) < 200

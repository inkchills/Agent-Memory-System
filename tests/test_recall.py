from datetime import date, datetime

from factory import put_card
from memlib import cards as C
from memlib import recall, store

TODAY = date(2026, 12, 4)


def layers(env):
    return store.get_layer("personal", env.project), store.get_layer("project", env.project)


def test_search_matches_and_records_usage(env):
    personal, _ = layers(env)
    put_card(personal)
    hits = recall.search(["PowerShell"], env.project, TODAY)
    assert [h.card.id for h in hits] == ["pitfall-ps-utf8"]
    recall.record_usage(hits)
    assert recall.usage_counts(datetime(2000, 1, 1))["pitfall-ps-utf8"] == 1
    assert recall.hit_ids_since(datetime(2000, 1, 1)) == {"pitfall-ps-utf8"}


def test_no_keyword_match_returns_nothing(env):
    personal, _ = layers(env)
    put_card(personal)
    assert recall.search(["kubernetes"], env.project, TODAY) == []


def test_project_layer_wins_same_subject(env):
    personal, project = layers(env)
    put_card(personal, body="全局说法。")
    put_card(project, id="pitfall-ps-utf8-proj", scope="project", body="项目说法。")
    hits = recall.search(["powershell"], env.project, TODAY)
    assert [(h.layer.name, h.card.id) for h in hits] == [("project", "pitfall-ps-utf8-proj")]


def test_overridden_personal_card_hidden_when_project_card_misses(env):
    personal, project = layers(env)
    put_card(personal, subject="shell.output-encoding", triggers=["powershell"])
    put_card(project, id="pitfall-ps-utf8-proj", scope="project", subject="shell.output-encoding", triggers=["pwsh"], body="先设 UTF8 再输出中文。")
    assert recall.search(["powershell"], env.project, TODAY) == []


def test_inactive_cards_excluded(env):
    personal, _ = layers(env)
    put_card(personal, id="a-stale", subject="s1", status="stale")
    put_card(personal, id="a-low", subject="s2", confidence="low")
    put_card(personal, id="a-old", subject="s3", created="2025-01-01")
    assert recall.search(["powershell"], env.project, TODAY) == []


def test_glob_scope_respects_path(env):
    _, project = layers(env)
    put_card(project, id="api-rule", scope="src/api/**", subject="api.rule", triggers=["api"], body="API 层统一返回 JSON。")
    assert recall.search(["api"], env.project, TODAY, path=str(env.project / "src" / "api" / "x.py"))
    assert recall.search(["api"], env.project, TODAY, path=str(env.project / "docs" / "a.md")) == []
    assert recall.search(["api"], env.project, TODAY)


def test_glob_scope_rejects_path_outside_project(env):
    _, project = layers(env)
    put_card(project, id="api-rule", scope="src/api/**", subject="api.rule", triggers=["api"], body="API 层统一返回 JSON。")
    assert recall.search(["api"], env.project, TODAY, path=str(env.tmp / "elsewhere" / "x.py")) == []


def test_global_scope_accepted_for_path_outside_project(env):
    personal, _ = layers(env)
    put_card(personal)
    hits = recall.search(["powershell"], env.project, TODAY, path=str(env.tmp / "elsewhere" / "x.py"))
    assert [h.card.id for h in hits] == ["pitfall-ps-utf8"]


def test_malformed_usage_entries_skipped(env):
    personal, _ = layers(env)
    put_card(personal)
    store.write_log(store.personal_root(), recall.USAGE_LOG, [
        {"id": "pitfall-ps-utf8", "ts": "2026-12-01T10:00:00"},
        {"id": "x"},
        {"id": "y", "ts": "not-a-date"},
        {"id": "z", "ts": "2026-12-01T10:00:00+08:00"},
    ])
    assert recall.usage_counts(datetime(2000, 1, 1)) == {"pitfall-ps-utf8": 1}
    assert [h.card.id for h in recall.search(["powershell"], env.project, TODAY)] == ["pitfall-ps-utf8"]


def test_limit(env):
    personal, _ = layers(env)
    for i in range(12):
        put_card(personal, id=f"pitfall-n{i:02d}", subject=f"s{i}")
    assert len(recall.search(["powershell"], env.project, TODAY)) == recall.DEFAULT_LIMIT


def test_format_lines():
    loc = C.Card(meta={"type": "location", "subject": "secret.k", "path": "C:/x"}, body="b")
    fact = C.Card(meta={"type": "fact", "subject": "tool.node.version", "value": "v20.19.5"}, body="b")
    tip = C.Card(meta={"type": "pitfall", "subject": "s"}, body="先设 UTF8。再跑。")
    assert recall.format_line(loc) == "secret.k → C:/x"
    assert recall.format_line(fact) == "[fact] tool.node.version = v20.19.5"
    assert recall.format_line(tip) == "[pitfall] 先设 UTF8。"

import json
import os
import shutil
from datetime import date, datetime
from pathlib import Path

import pytest

from factory import put_card
from memlib import cards as C
from memlib import cli, evaluate, events, recall, store

EVAL = Path(__file__).resolve().parent / "eval"
TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 12, 0, 0)
INACTIVE = {"loc-vpn-config", "pitfall-ps-profile-slow", "fact-java-version"}
SHADOWED = "proc-pytest-default"


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    root = tmp_path / "eval"
    shutil.copytree(EVAL, root)
    monkeypatch.setenv("MEMORY_HOME", str(root / "personal"))
    monkeypatch.setenv("MEMCTL_TODAY", TODAY.isoformat())
    return root


def _corpus_cards(root):
    layers = store.layers(root / "project")
    assert [layer.name for layer in layers] == ["project", "personal"]
    return [(layer, card) for layer in layers for card in store.list_cards(layer)]


# --- synthetic corpus ---

def test_corpus_is_valid_and_covers_the_spec(corpus, monkeypatch, capsys):
    monkeypatch.chdir(corpus / "project")
    assert cli.main(["lint"]) == 0
    assert capsys.readouterr().out.strip() == "ok"
    cards = _corpus_cards(corpus)
    published = [c for _, c in cards if c.meta["status"] == "published"]
    assert len(published) >= 15
    assert {c.meta["type"] for c in published} == set(C.TYPES)
    for layer, card in cards:
        assert card.path.name == f"{card.id}.md"
        assert (card.meta["scope"] == "global") == (layer.name == "personal")
        for evidence in card.meta["evidence"]:
            assert evidence["sha"] == C.excerpt_sha(evidence["excerpt"])
    by_id = {c.id: c for _, c in cards}
    assert by_id["loc-vpn-config"].meta["status"] == "stale"
    assert by_id["pitfall-ps-profile-slow"].meta["confidence"] == "low"
    assert not recall.is_active(by_id["fact-java-version"], TODAY)
    assert by_id[SHADOWED].meta["subject"] == by_id["proc-pytest-project"].meta["subject"]
    assert any(c.meta["scope"] not in ("global", "project") for _, c in cards)


def test_cases_file_shape():
    cases = evaluate.load_cases(EVAL / "cases.yaml")
    assert len(cases) >= 20
    assert sum(1 for c in cases if not c["expect"]) >= 4
    assert sum(1 for c in cases if c.get("path")) >= 2


def test_retrieval_meets_regression_thresholds(corpus):
    cases = evaluate.load_cases(corpus / "cases.yaml")
    result = evaluate.retrieval(cases, corpus / "project", TODAY)
    summary = {k: result[k] for k in ("hit_at_1", "hit_at_k", "mrr", "false_recall", "misses", "false_hits")}
    assert result["hit_at_k"] >= 0.85, summary
    assert result["hit_at_1"] >= 0.6, summary
    assert result["false_recall"] <= 0.2, summary


def test_retrieval_never_returns_inactive_or_shadowed_cards(corpus):
    for case in evaluate.load_cases(corpus / "cases.yaml"):
        path = str(corpus / "project" / case["path"]) if case.get("path") else None
        ids = {h.card.id for h in recall.search(case["keywords"], corpus / "project", TODAY, path=path)}
        assert not ids & (INACTIVE | {SHADOWED}), case["task"]


def test_retrieval_does_not_write_usage(corpus):
    evaluate.retrieval(evaluate.load_cases(corpus / "cases.yaml"), corpus / "project", TODAY)
    assert not (corpus / "personal" / recall.USAGE_LOG).exists()


# --- load_cases / retrieval unit ---

@pytest.mark.parametrize("text", [
    "task: x",
    "- just a string",
    "- {keywords: [a], expect: []}",
    "- {task: '', keywords: [a], expect: []}",
    "- {task: t, keywords: [], expect: []}",
    "- {task: t, keywords: a, expect: []}",
    "- {task: t, keywords: [1], expect: []}",
    "- {task: t, keywords: [a]}",
    "- {task: t, keywords: [a], expect: x}",
    "- {task: t, keywords: [a], expect: [], path: 3}",
])
def test_load_cases_rejects_bad_shape(tmp_path, text):
    path = tmp_path / "cases.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        evaluate.load_cases(path)


def test_retrieval_metrics(env):
    personal = store.get_layer("personal", env.project)
    put_card(personal)
    put_card(personal, id="pitfall-ps-chain", subject="powershell.chain", triggers=["powershell", "&&"],
             body="PowerShell 5 不支持 && 串联命令，要用分号。")
    cases = [
        {"task": "first", "keywords": ["乱码"], "expect": ["pitfall-ps-utf8"]},
        {"task": "second", "keywords": ["powershell", "&&"], "expect": ["pitfall-ps-utf8"]},
        {"task": "missing", "keywords": ["docker"], "expect": ["pitfall-ps-utf8"]},
        {"task": "clean", "keywords": ["kubectl"], "expect": []},
        {"task": "noisy", "keywords": ["powershell"], "expect": []},
    ]
    result = evaluate.retrieval(cases, env.project, TODAY)
    assert (result["cases"], result["positives"], result["negatives"]) == (5, 3, 2)
    assert result["hit_at_1"] == pytest.approx(1 / 3)
    assert result["hit_at_k"] == pytest.approx(2 / 3)
    assert result["mrr"] == pytest.approx((1 + 1 / 2) / 3)
    assert result["false_recall"] == pytest.approx(1 / 2)
    assert result["misses"] == ["missing"] and result["false_hits"] == ["noisy"]


def test_retrieval_without_cases_of_a_kind(env):
    result = evaluate.retrieval([{"task": "n", "keywords": ["x"], "expect": []}], env.project, TODAY)
    assert result["hit_at_1"] is None and result["hit_at_k"] is None and result["mrr"] is None
    assert result["false_recall"] == 0


# --- wrong_memory ---

def _log(root, name, entries):
    root.mkdir(parents=True, exist_ok=True)
    (root / name).write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")


def test_wrong_memory(env):
    project_root = env.project / ".cursor" / "memory"
    _log(env.personal, recall.USAGE_LOG, [
        {"ts": "2026-11-20T10:00:00", "id": "card-a", "layer": "personal"},
        {"ts": "2026-11-23T10:00:00", "id": "card-a", "layer": "personal"},
        {"ts": "2026-11-25T10:00:00", "id": "card-b", "layer": "personal"},
        {"ts": "2026-10-01T10:00:00", "id": "card-c", "layer": "personal"},
        {"ts": "2026-11-28T10:00:00", "id": "card-d", "layer": "project"},
        {"ts": "2026-12-05T10:00:00", "id": "card-e", "layer": "personal"},
        {"ts": "broken", "id": "card-f"},
    ])
    _log(env.personal, "audit.jsonl", [
        {"ts": "2026-11-22T09:00:00", "action": "flag", "id": "card-a"},
        {"ts": "2026-11-24T09:00:00", "action": "demote", "id": "card-b"},
        {"ts": "2026-11-26T09:00:00", "action": "retired", "id": "card-c"},
        {"ts": "2026-11-29T09:00:00", "action": "renew", "id": "card-b"},
    ])
    _log(project_root, "audit.jsonl", [
        {"ts": "2026-11-28T11:00:00", "action": "publish", "id": "card-d"},
        {"ts": "2026-11-29T11:00:00", "action": "superseded", "id": "card-d"},
    ])
    result = evaluate.wrong_memory(env.project, NOW)
    assert result["hit_cards"] == 3 and result["bad_cards"] == 2
    assert result["rate"] == pytest.approx(2 / 3)
    assert result["bad"] == ["card-a", "card-d"]


def test_wrong_memory_ignores_audit_after_now(env):
    _log(env.personal, recall.USAGE_LOG, [{"ts": "2026-11-20T10:00:00", "id": "card-a"}])
    _log(env.personal, "audit.jsonl", [{"ts": "2026-12-05T09:00:00", "action": "flag", "id": "card-a"}])
    result = evaluate.wrong_memory(env.project, NOW)
    assert (result["hit_cards"], result["bad_cards"], result["bad"]) == (1, 0, [])
    assert result["rate"] == 0


def test_wrong_memory_empty(env):
    result = evaluate.wrong_memory(env.project, NOW)
    assert (result["hit_cards"], result["bad_cards"], result["rate"], result["bad"]) == (0, 0, None, [])


# --- corrections ---

def _events(env, entries):
    _log(env.personal, events.EVENTS, entries)


def test_corrections_weekly_and_repeated(env):
    _events(env, [
        {"ts": "2026-10-01T10:00:00", "kind": "correction", "subjects": ["z"]},
        {"ts": "2026-11-18T10:00:00", "kind": "correction", "subjects": ["y"]},
        {"ts": "2026-11-30T10:00:00", "kind": "correction", "subjects": ["x", "y", "x"]},
        {"ts": "2026-12-01T10:00:00", "kind": "correction", "subjects": ["x", "z"]},
        {"ts": "2026-12-02T10:00:00", "kind": "inject", "tokens": 100},
        {"ts": "2026-12-05T10:00:00", "kind": "correction", "subjects": ["z"]},
    ])
    result = evaluate.corrections(NOW)
    assert [w["week"] for w in result["weekly"]] == [f"2026-W{n}" for n in range(42, 50)]
    assert [w["count"] for w in result["weekly"]] == [0, 0, 0, 0, 0, 1, 0, 2]
    assert result["repeated_subjects"] == ["x", "y"]


def test_corrections_zero_fill_across_year(env):
    _events(env, [{"ts": "2026-12-29T10:00:00", "kind": "correction", "subjects": []}])
    result = evaluate.corrections(datetime(2027, 1, 6, 9, 0), weeks=3)
    assert result["weekly"] == [{"week": "2026-W52", "count": 0}, {"week": "2026-W53", "count": 1},
                                {"week": "2027-W01", "count": 0}]


def test_corrections_empty(env):
    result = evaluate.corrections(NOW)
    assert len(result["weekly"]) == 8 and all(w["count"] == 0 for w in result["weekly"])
    assert result["repeated_subjects"] == []


# --- tokens ---

def test_tokens(env):
    _events(env, [
        {"ts": "2026-10-01T10:00:00", "kind": "inject", "tokens": 9999, "hot_lines": 9},
        {"ts": "2026-11-20T10:00:00", "kind": "inject", "tokens": 300, "hot_lines": 2},
        {"ts": "2026-11-21T10:00:00", "kind": "inject", "tokens": 500, "hot_lines": 4},
        {"ts": "2026-11-22T10:00:00", "kind": "inject", "tokens": 400, "hot_lines": 3},
        {"ts": "2026-11-22T11:00:00", "kind": "inject", "tokens": "many"},
        {"ts": "2026-11-23T10:00:00", "kind": "recall", "hits": 0, "tokens": 10},
        {"ts": "2026-11-23T11:00:00", "kind": "recall", "hits": 2, "tokens": 50},
        {"ts": "2026-11-23T12:00:00", "kind": "recall", "hits": 3, "tokens": 60},
        {"ts": "2026-11-23T13:00:00", "kind": "recall", "hits": 0, "tokens": 10},
        {"ts": "2026-11-23T14:00:00", "kind": "recall", "hits": True, "tokens": 10},
    ])
    result = evaluate.tokens(NOW)
    assert result["inject_samples"] == 3 and result["recall_samples"] == 4
    assert result["inject_avg"] == pytest.approx(400)
    assert result["inject_max"] == 500
    assert result["inject_within_target"] == pytest.approx(2 / 3)
    assert result["recall_avg"] == pytest.approx(32.5)
    assert result["recall_zero_hit_rate"] == pytest.approx(0.5)


def test_tokens_empty(env):
    result = evaluate.tokens(NOW)
    assert result["inject_samples"] == 0 and result["recall_samples"] == 0
    for key in ("inject_avg", "inject_max", "inject_within_target", "recall_avg", "recall_zero_hit_rate"):
        assert result[key] is None


# --- run / render / baseline ---

def test_run_without_and_with_cases(corpus):
    plain = evaluate.run(corpus / "project", TODAY, NOW)
    assert "retrieval" not in plain
    assert {"wrong_memory", "corrections", "tokens"} <= set(plain)
    full = evaluate.run(corpus / "project", TODAY, NOW, cases_path=corpus / "cases.yaml")
    assert full["retrieval"]["hit_at_k"] >= 0.85


def test_render_empty_logs(env):
    text = evaluate.render(evaluate.run(env.project, TODAY, NOW))
    assert text.startswith("# 记忆评估报告")
    assert "检索命中率" not in text
    for title in ("错误记忆率", "纠正趋势", "token 预算"):
        assert title in text
    assert "无数据" in text


def test_render_with_baseline_shows_deltas(corpus):
    result = evaluate.run(corpus / "project", TODAY, NOW, cases_path=corpus / "cases.yaml")
    baseline = json.loads(json.dumps(result))
    baseline["retrieval"]["hit_at_1"] = result["retrieval"]["hit_at_1"] - 0.1
    text = evaluate.render(result, baseline)
    assert "检索命中率" in text and "hit@8" in text
    assert "较基线 +0.10" in text
    assert "较基线 +0.00" in text


def test_baseline_roundtrip(env):
    assert evaluate.load_baseline() is None
    result = evaluate.run(env.project, TODAY, NOW)
    evaluate.save_baseline(result)
    assert (env.personal / "eval-baseline.json").exists()
    assert evaluate.load_baseline() == json.loads(json.dumps(result))
    (env.personal / "eval-baseline.json").write_text("{broken", encoding="utf-8")
    assert evaluate.load_baseline() is None


# --- CLI ---

def _eval(capsys, *argv):
    code = cli.main(["eval", *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_cli_eval_against_corpus(env, tmp_path, capsys):
    root = tmp_path / "corpus"
    shutil.copytree(EVAL, root)
    args = ["--cases", str(root / "cases.yaml"), "--memory-home", str(root / "personal"), "--project", str(root / "project")]
    code, out, _ = _eval(capsys, *args)
    assert code == 0 and "检索命中率" in out and "较基线" not in out
    assert os.environ["MEMORY_HOME"] == str(env.personal)

    code, out, _ = _eval(capsys, *args, "--save-baseline")
    assert code == 0 and (root / "personal" / "eval-baseline.json").exists()
    assert not (env.personal / "eval-baseline.json").exists()
    code, out, _ = _eval(capsys, *args)
    assert "较基线 +0.00" in out

    code, out, _ = _eval(capsys, *args, "--json")
    data = json.loads(out)
    assert code == 0 and data["retrieval"]["hit_at_k"] >= 0.85


def test_cli_eval_without_cases_uses_real_logs(env, capsys):
    events.record("inject", tokens=200, hot_lines=1)
    code, out, _ = _eval(capsys)
    assert code == 0 and "检索命中率" not in out and "样本 1" in out


@pytest.mark.parametrize("text", ["task: not a list", "- {task: t}"])
def test_cli_eval_bad_cases(env, capsys, text):
    bad = env.tmp / "bad.yaml"
    bad.write_text(text, encoding="utf-8")
    code, _, err = _eval(capsys, "--cases", str(bad))
    assert code == 1 and err.startswith("error:")


def test_cli_eval_missing_cases_file(env, capsys):
    code, _, err = _eval(capsys, "--cases", str(env.tmp / "nope.yaml"))
    assert code == 1 and err.startswith("error:")

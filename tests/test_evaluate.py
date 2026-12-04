import json
import os
import shutil
from datetime import date, datetime
from pathlib import Path

import pytest

from factory import put_card
from memlib import cards as C
from memlib import cli, evaluate, events, hot, recall, store

EVAL = Path(__file__).resolve().parent / "eval"
TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 12, 0, 0)
INACTIVE = {"loc-vpn-config", "pitfall-ps-profile-slow", "fact-java-version"}
SHADOWED = "proc-pytest-default"


CARD_DIRS = (Path("personal") / "cards", Path("project") / ".cursor" / "memory" / "cards")
# Each task is reachable through exactly one scoring route; see tests/eval/cases.yaml.
GLOB_POSITIVES = ("给 src/api 的客户端加请求", "上游接口偶尔卡死")
GLOB_NEGATIVE = "docs 下的笔记提到请求挂起（只有 src/api 的卡匹配，路径不符，不应返回）"
ONLY_VIA = (
    "换成清华的 PyPI 源（只能靠正文命中）",
    "脚本要求 v20.19 以上（只能靠 value 命中）",
    "转视频要用 ffmpeg（只能靠 path 命中）",
    "git 的工作流约定（只能靠 subject 命中）",
    "项目依赖 node.js 运行时（只能靠触发词子串命中）",
    "讨论迁移到 PostgreSQL（只能靠触发词子串命中）",
    "用 poetry 还是 venv 建环境（只有第二个关键词命中）",
)


def _copy_corpus(root: Path, source: Path = EVAL) -> Path:
    """Copy only the cards and cases, never runtime logs or baselines left in the source."""
    for sub in CARD_DIRS:
        shutil.copytree(source / sub, root / sub)
    shutil.copy(source / "cases.yaml", root / "cases.yaml")
    return root


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    root = _copy_corpus(tmp_path / "eval")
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


def _ranked(corpus, case):
    path = str(corpus / "project" / case["path"]) if case.get("path") else None
    return [h.card.id for h in recall.search(case["keywords"], corpus / "project", TODAY, path=path)]


def test_retrieval_probes_each_scoring_route(corpus):
    cases = {c["task"]: c for c in evaluate.load_cases(corpus / "cases.yaml")}
    for task in GLOB_POSITIVES:
        assert _ranked(corpus, cases[task])[:1] == cases[task]["expect"], task
    assert _ranked(corpus, cases[GLOB_NEGATIVE]) == []
    for task in ONLY_VIA:
        assert cases[task]["expect"][0] in _ranked(corpus, cases[task]), task


# Rank of the first expected id for every positive case (None = not in the top k).
EXPECTED_RANKS = {
    "PowerShell 打印中文出现乱码": 1,
    "终端里中文显示成问号，想设 UTF-8": 1,
    "用 && 串两条命令时报语法错误": 1,
    "调 OpenAI 接口需要 key": 1,
    "找 Claude 的 API 密钥放在哪": 1,
    "排查问题要看调试日志": 1,
    "确认本机 node 是哪个版本": 1,
    "找 Python 解释器装在哪": 1,
    "新功能能不能用 3.12 的语法": 1,
    "pip install 卡住很慢": 1,
    "激活 venv 提示禁止运行脚本": 1,
    "在这个项目里跑单元测试": 1,
    "要不要换成 Postgres": 1,
    "修改服务端口配置": 1,
    "给 src/api 的客户端加请求": 1,
    "上游接口偶尔卡死": 1,
    "项目里该怎么打日志": 1,
    "写 commit message": 1,
    "回复用户用什么语言": 1,
    "功能分支怎么合并回主干": 1,
    "数据存在哪种存储里": 1,
    "测试里和日期有关的断言时好时坏": 1,
    "终端输出全是方块字符（只有同义词，关键词检索预期会漏）": None,
    "换成清华的 PyPI 源（只能靠正文命中）": 1,
    "脚本要求 v20.19 以上（只能靠 value 命中）": 1,
    "转视频要用 ffmpeg（只能靠 path 命中）": 1,
    "git 的工作流约定（只能靠 subject 命中）": 1,
    "项目依赖 node.js 运行时（只能靠触发词子串命中）": 1,
    "讨论迁移到 PostgreSQL（只能靠触发词子串命中）": 1,
    "用 poetry 还是 venv 建环境（只有第二个关键词命中）": 1,
}


def test_retrieval_misses_false_hits_and_ranks_snapshot(corpus):
    # Pinned on purpose: when recall improves or regresses, update these deliberately.
    cases = evaluate.load_cases(corpus / "cases.yaml")
    result = evaluate.retrieval(cases, corpus / "project", TODAY)
    assert sorted(result["misses"]) == ["终端输出全是方块字符（只有同义词，关键词检索预期会漏）"]
    # Documents the known weakness that a single +1 body match returns a card: with the docs path the
    # src/api/** card is excluded, and proc-pip-mirror comes back with score 1 via "经常超时" in its body.
    # A future minimum-score change must update this and the body/value/path-only probes together.
    assert sorted(result["false_hits"]) == ["docs 下的笔记提到超时"]
    assert result["false_recall"] == pytest.approx(1 / 7)
    ranks = {}
    for case in cases:
        if case["expect"]:
            ids = _ranked(corpus, case)
            ranks[case["task"]] = next((i for i, card_id in enumerate(ids, 1) if card_id in case["expect"]), None)
    assert ranks == EXPECTED_RANKS


def test_corpus_tests_ignore_runtime_files_in_source(tmp_path):
    source = _copy_corpus(tmp_path / "source")
    (source / "personal" / "eval-baseline.json").write_text(json.dumps({"retrieval": {"hit_at_1": 0.0}}), encoding="utf-8")
    (source / "personal" / recall.USAGE_LOG).write_text(
        json.dumps({"ts": "2026-12-03T10:00:00", "id": "loc-openai-key"}) + "\n", encoding="utf-8")
    root = _copy_corpus(tmp_path / "eval", source=source)
    assert not (root / "personal" / "eval-baseline.json").exists()
    assert not (root / "personal" / recall.USAGE_LOG).exists()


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


def test_wrong_memory_reads_audit_of_every_project_in_usage(env):
    alpha, beta = env.tmp / "alpha", env.tmp / "beta"
    _log(env.personal, recall.USAGE_LOG, [
        {"ts": "2026-11-20T10:00:00", "id": "card-a", "layer": "project", "project": str(alpha)},
        {"ts": "2026-11-21T10:00:00", "id": "card-b", "layer": "project", "project": str(beta)},
        {"ts": "2026-11-22T10:00:00", "id": "card-c", "layer": "project", "project": str(env.tmp / "gone")},
        {"ts": "2026-11-23T10:00:00", "id": "card-d", "layer": "personal", "project": None},
    ])
    _log(alpha / ".cursor" / "memory", "audit.jsonl", [{"ts": "2026-11-25T09:00:00", "action": "flag", "id": "card-a"}])
    _log(beta / ".cursor" / "memory", "audit.jsonl", [{"ts": "2026-11-25T09:00:00", "action": "retired", "id": "card-b"}])
    result = evaluate.wrong_memory(env.project, NOW)
    assert (result["hit_cards"], result["bad"]) == (4, ["card-a", "card-b"])


def test_read_usage_is_public(env):
    _log(env.personal, recall.USAGE_LOG, [
        {"ts": "2026-11-20T10:00:00", "id": "card-a", "project": "P"},
        {"ts": "2026-11-21T10:00:00", "id": "card-b"},
        {"ts": "2026-11-21T10:00:00+08:00", "id": "card-c"},
    ])
    assert [(u.id, u.ts, u.project) for u in recall.read_usage()] == [
        ("card-a", datetime(2026, 11, 20, 10), "P"), ("card-b", datetime(2026, 11, 21, 10), None)]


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
    assert result["target"] == hot.INJECT_TARGET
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
    assert "较基线 +0.10，变好" in text
    assert "较基线 +0.00，持平" in text


def _line(text, prefix):
    return next(line for line in text.splitlines() if line.startswith(prefix))


def test_render_marks_delta_direction(corpus):
    result = evaluate.run(corpus / "project", TODAY, NOW, cases_path=corpus / "cases.yaml")
    r = result["retrieval"]
    baseline = json.loads(json.dumps(result))
    baseline["retrieval"].update(hit_at_1=r["hit_at_1"] + 0.1, false_recall=r["false_recall"] + 0.1,
                                 mrr=r["mrr"] - 0.05)
    text = evaluate.render(result, baseline)
    assert "较基线 -0.10，变差" in _line(text, "- hit@1")
    assert "较基线 -0.10，变好" in _line(text, "- 反例误召回率")
    assert "较基线 +0.05，变好" in _line(text, "- MRR")


def test_render_marks_token_and_rate_directions(env):
    _events(env, [{"ts": "2026-11-20T10:00:00", "kind": "inject", "tokens": 400, "hot_lines": 2},
                  {"ts": "2026-11-21T10:00:00", "kind": "recall", "hits": 0, "tokens": 40}])
    _log(env.personal, recall.USAGE_LOG, [{"ts": "2026-11-20T10:00:00", "id": "card-a"}])
    result = evaluate.run(env.project, TODAY, NOW)
    baseline = json.loads(json.dumps(result))
    baseline["tokens"].update(inject_avg=300, inject_within_target=0.5, recall_avg=50, recall_zero_hit_rate=0.5)
    baseline["wrong_memory"]["rate"] = 0.5
    text = evaluate.render(result, baseline)
    inject, recall_line = _line(text, "- 注入"), _line(text, "- recall 输出")
    assert "较基线 +100.0，变差" in inject and "较基线 +0.50，变好" in inject
    assert "较基线 -10.0，变好" in recall_line and "较基线 +0.50，变差" in recall_line
    assert "较基线 -0.50，变好" in _line(text, "- 被 recall 命中的卡")


def test_render_skips_retrieval_deltas_when_cases_differ(corpus):
    result = evaluate.run(corpus / "project", TODAY, NOW, cases_path=corpus / "cases.yaml")
    assert result["retrieval"]["cases_file"] == str((corpus / "cases.yaml").resolve())
    for change in ({"cases_file": str(corpus / "other.yaml")}, {"cases": result["retrieval"]["cases"] - 1}):
        baseline = json.loads(json.dumps(result))
        baseline["retrieval"].update(change)
        text = evaluate.render(result, baseline)
        section = text.split("## 错误记忆率")[0]
        assert "基线用例不同" in section and "较基线" not in section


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
    root = _copy_corpus(tmp_path / "corpus")
    home = ["--memory-home", str(root / "personal"), "--project", str(root / "project")]
    args = ["--cases", str(root / "cases.yaml"), *home]
    code, out, _ = _eval(capsys, *args)
    assert code == 0 and "检索命中率" in out and "较基线" not in out
    assert os.environ["MEMORY_HOME"] == str(env.personal)

    code, out, _ = _eval(capsys, *args, "--save-baseline")
    assert code == 0 and (root / "personal" / "eval-baseline.json").exists()
    assert not (env.personal / "eval-baseline.json").exists()
    code, out, _ = _eval(capsys, *args)
    assert "较基线 +0.00，持平" in out

    shutil.copy(root / "cases.yaml", root / "other.yaml")
    code, out, _ = _eval(capsys, "--cases", str(root / "other.yaml"), *home)
    assert code == 0 and "基线用例不同" in out

    code, out, _ = _eval(capsys, *args, "--json")
    data = json.loads(out)
    assert code == 0 and data["retrieval"]["hit_at_k"] >= 0.85


def test_cli_eval_today_applies_only_to_that_run(env, tmp_path, capsys, monkeypatch):
    root = _copy_corpus(tmp_path / "corpus")
    monkeypatch.setenv("MEMCTL_TODAY", "2028-01-01")
    args = ["--cases", str(root / "cases.yaml"), "--memory-home", str(root / "personal"),
            "--project", str(root / "project"), "--json"]
    code, out, _ = _eval(capsys, *args)
    assert code == 0 and json.loads(out)["retrieval"]["hit_at_k"] < 0.5
    code, out, _ = _eval(capsys, *args, "--today", "2026-12-04")
    assert code == 0 and json.loads(out)["retrieval"]["hit_at_k"] >= 0.85
    assert os.environ["MEMCTL_TODAY"] == "2028-01-01"
    monkeypatch.delenv("MEMCTL_TODAY")
    assert _eval(capsys, *args, "--today", "2026-12-04")[0] == 0
    assert "MEMCTL_TODAY" not in os.environ


def test_cli_eval_rejects_bad_today(env, capsys):
    with pytest.raises(SystemExit):
        cli.main(["eval", "--today", "yesterday"])
    assert os.environ["MEMCTL_TODAY"] == "2026-12-04"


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

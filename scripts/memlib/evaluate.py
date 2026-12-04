"""`memctl eval`: retrieval benchmark plus metrics from usage, audit and event logs."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

import yaml

from . import events, recall, store

BASELINE = "eval-baseline.json"
WINDOW_DAYS = 30
WEEKS = 8
INJECT_TARGET = 450
BAD_ACTIONS = ("flag", "superseded", "retired", "demote")
HIGHER_IS_BETTER = {"hit_at_1", "hit_at_k", "mrr", "inject_within_target"}
LOWER_IS_BETTER = {"false_recall", "rate", "recall_zero_hit_rate", "recall_avg", "inject_avg"}


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _ratio(part: float, whole: int) -> float | None:
    return part / whole if whole else None


def _str_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def load_cases(path) -> list[dict]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("cases file must be a YAML list")
    for number, case in enumerate(data, 1):
        if not isinstance(case, dict):
            raise ValueError(f"case {number}: must be a mapping")
        if not isinstance(case.get("task"), str) or not case["task"]:
            raise ValueError(f"case {number}: task must be a non-empty string")
        if not _str_list(case.get("keywords")) or not case["keywords"]:
            raise ValueError(f"case {number}: keywords must be a non-empty list of strings")
        if not _str_list(case.get("expect")):
            raise ValueError(f"case {number}: expect must be a list of card ids")
        if "path" in case and not (isinstance(case["path"], str) and case["path"]):
            raise ValueError(f"case {number}: path must be a non-empty string")
    return data


def retrieval(cases: list[dict], cwd: Path, today: date, k: int = recall.DEFAULT_LIMIT) -> dict:
    positives = negatives = hit1 = hitk = false = 0
    reciprocal = 0.0
    misses, false_hits = [], []
    for case in cases:
        path = str(Path(cwd) / case["path"]) if case.get("path") else None
        ids = [h.card.id for h in recall.search(case["keywords"], cwd, today, path=path, limit=k)]
        if not case["expect"]:
            negatives += 1
            if ids:
                false += 1
                false_hits.append(case["task"])
            continue
        positives += 1
        rank = next((i for i, card_id in enumerate(ids, 1) if card_id in case["expect"]), None)
        if rank is None:
            misses.append(case["task"])
            continue
        hitk += 1
        hit1 += rank == 1
        reciprocal += 1 / rank
    return {
        "k": k, "cases": len(cases), "positives": positives, "negatives": negatives,
        "hit_at_1": _ratio(hit1, positives), "hit_at_k": _ratio(hitk, positives), "mrr": _ratio(reciprocal, positives),
        "false_recall": _ratio(false, negatives), "misses": misses, "false_hits": false_hits,
    }


def wrong_memory(cwd: Path, now: datetime, window_days: int = WINDOW_DAYS) -> dict:
    since = now - timedelta(days=window_days)
    first_hit: dict[str, datetime] = {}
    roots = [layer.root for layer in store.layers(cwd)]
    for usage in recall.read_usage():
        if not since <= usage.ts <= now:
            continue
        if usage.id not in first_hit or usage.ts < first_hit[usage.id]:
            first_hit[usage.id] = usage.ts
        if usage.project:
            root = Path(usage.project) / ".cursor" / "memory"
            if (root / "audit.jsonl").is_file():
                roots.append(root)
    bad = set()
    for root in _unique_paths(roots):
        for entry in store.read_log(root, "audit.jsonl"):
            card_id, ts = entry.get("id"), events.timestamp(entry)
            if entry.get("action") in BAD_ACTIONS and card_id in first_hit and ts and first_hit[card_id] <= ts <= now:
                bad.add(card_id)
    return {"window_days": window_days, "hit_cards": len(first_hit), "bad_cards": len(bad),
            "rate": _ratio(len(bad), len(first_hit)), "bad": sorted(bad)}


def _unique_paths(paths: list[Path]) -> list[Path]:
    seen, result = set(), []
    for path in paths:
        key = path.resolve()
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def _week_label(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year}-W{week:02d}"


def corrections(now: datetime, weeks: int = WEEKS) -> dict:
    monday = now.date() - timedelta(days=now.weekday())
    start = monday - timedelta(weeks=weeks - 1)
    counts = {_week_label(start + timedelta(weeks=i)): 0 for i in range(weeks)}
    subject_events: dict[str, int] = {}
    for entry in events.read(since=datetime.combine(start, time.min), kind="correction"):
        ts = events.timestamp(entry)
        if ts > now:
            continue
        counts[_week_label(ts.date())] += 1
        subjects = entry.get("subjects")
        for subject in set(subjects) if isinstance(subjects, list) else ():
            if isinstance(subject, str):
                subject_events[subject] = subject_events.get(subject, 0) + 1
    return {"weekly": [{"week": week, "count": count} for week, count in counts.items()],
            "repeated_subjects": sorted(s for s, n in subject_events.items() if n >= 2)}


def tokens(now: datetime, window_days: int = WINDOW_DAYS, target: int = INJECT_TARGET) -> dict:
    window = [e for e in events.read(since=now - timedelta(days=window_days)) if events.timestamp(e) <= now]
    inject = [e["tokens"] for e in window if e["kind"] == "inject" and _is_number(e.get("tokens"))]
    recalls = [e for e in window if e["kind"] == "recall" and _is_number(e.get("tokens")) and _is_number(e.get("hits"))]
    return {
        "window_days": window_days, "target": target,
        "inject_avg": _ratio(sum(inject), len(inject)),
        "inject_max": max(inject) if inject else None,
        "inject_within_target": _ratio(sum(1 for t in inject if t <= target), len(inject)),
        "recall_avg": _ratio(sum(e["tokens"] for e in recalls), len(recalls)),
        "recall_zero_hit_rate": _ratio(sum(1 for e in recalls if e["hits"] == 0), len(recalls)),
        "inject_samples": len(inject), "recall_samples": len(recalls),
    }


def run(cwd: Path, today: date, now: datetime, cases_path=None) -> dict:
    result = {}
    if cases_path is not None:
        result["retrieval"] = retrieval(load_cases(cases_path), cwd, today)
        result["retrieval"]["cases_file"] = str(Path(cases_path).resolve())
    result["wrong_memory"] = wrong_memory(cwd, now)
    result["corrections"] = corrections(now)
    result["tokens"] = tokens(now)
    return result


def _fmt(value, digits: int = 2) -> str:
    return "无数据" if value is None else f"{value:.{digits}f}"


def _metric(result: dict, baseline: dict | None, section: str, key: str, digits: int = 2) -> str:
    value = result[section][key]
    text = _fmt(value, digits)
    old = ((baseline or {}).get(section) or {}).get(key)
    if _is_number(value) and _is_number(old):
        delta = value - old
        if round(delta, digits) == 0:
            verdict = "持平"
        elif key in HIGHER_IS_BETTER:
            verdict = "变好" if delta > 0 else "变差"
        elif key in LOWER_IS_BETTER:
            verdict = "变好" if delta < 0 else "变差"
        else:
            verdict = "变化"
        text += f"（较基线 {delta:+.{digits}f}，{verdict}）"
    return text


def _retrieval_comparable(current: dict, base: dict) -> bool:
    return base.get("cases_file") == current.get("cases_file") and base.get("cases") == current["cases"]


def render(result: dict, baseline: dict | None = None) -> str:
    out = ["# 记忆评估报告"]
    r = result.get("retrieval")
    if r:
        base_r = (baseline or {}).get("retrieval")
        note = None
        if isinstance(base_r, dict) and not _retrieval_comparable(r, base_r):
            note = f"- 基线用例不同（基线：{base_r.get('cases_file')}，{base_r.get('cases')} 条），不比较检索差值"
            baseline = {k: v for k, v in baseline.items() if k != "retrieval"}
        out += [
            f"\n## 检索命中率（用例 {r['cases']} 条：正例 {r['positives']}，反例 {r['negatives']}）",
            f"- hit@1：{_metric(result, baseline, 'retrieval', 'hit_at_1')}",
            f"- hit@{r['k']}：{_metric(result, baseline, 'retrieval', 'hit_at_k')}",
            f"- MRR：{_metric(result, baseline, 'retrieval', 'mrr')}",
            f"- 反例误召回率：{_metric(result, baseline, 'retrieval', 'false_recall')}",
        ]
        if note:
            out.append(note)
        if r["misses"]:
            out.append("- 未命中：" + "；".join(r["misses"]))
        if r["false_hits"]:
            out.append("- 误召回：" + "；".join(r["false_hits"]))
    w = result["wrong_memory"]
    out += [
        f"\n## 错误记忆率（近 {w['window_days']} 天）",
        f"- 被 recall 命中的卡 {w['hit_cards']} 张，命中后被标记复核、替代、退役或降级的 {w['bad_cards']} 张，"
        f"比例 {_metric(result, baseline, 'wrong_memory', 'rate')}",
    ]
    if w["bad"]:
        out.append("- 问题卡：" + "、".join(w["bad"]))
    c = result["corrections"]
    out.append(f"\n## 纠正趋势（近 {len(c['weekly'])} 周）")
    out += [f"- {w_['week']}：{w_['count']}" for w_ in c["weekly"]]
    out.append("- 重复出错的主题：" + ("、".join(c["repeated_subjects"]) or "无"))
    t = result["tokens"]
    out += [
        f"\n## token 预算（近 {t['window_days']} 天）",
        f"- 注入：平均 {_metric(result, baseline, 'tokens', 'inject_avg', 1)}，"
        f"最大 {_fmt(t['inject_max'], 0)}，≤ {t['target']} 的比例 {_metric(result, baseline, 'tokens', 'inject_within_target')}"
        f"（样本 {t['inject_samples']}）",
        f"- recall 输出：平均 {_metric(result, baseline, 'tokens', 'recall_avg', 1)}，"
        f"零命中率 {_metric(result, baseline, 'tokens', 'recall_zero_hit_rate')}（样本 {t['recall_samples']}）",
    ]
    return "\n".join(out)


def save_baseline(result: dict) -> None:
    root = store.personal_root()
    root.mkdir(parents=True, exist_ok=True)
    (root / BASELINE).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def load_baseline() -> dict | None:
    path = store.personal_root() / BASELINE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None

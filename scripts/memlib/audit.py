"""Audit report plus deterministic expiry of locations and facts."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import cards as C
from . import gate, hot, lifecycle, recall, safety, store

UNUSED_DAYS = 90
REVIEW_MARK = "review-mark"


@dataclass
class Report:
    stale: list[str] = field(default_factory=list)
    reverified: list[str] = field(default_factory=list)
    due: list[str] = field(default_factory=list)
    overdue: list[str] = field(default_factory=list)
    unused: list[str] = field(default_factory=list)
    needs_review: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    auto_published: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    hot_tokens: int = 0

    def render(self) -> str:
        sections = [
            ("已自动标为失效", self.stale),
            ("事实重新验证", self.reverified),
            ("自上次审核以来自动发布", self.auto_published),
            ("待复核（被纠正过）", self.needs_review),
            ("未裁决的冲突", self.conflicts),
            ("已到复核期", self.due),
            ("逾期超过 30 天（已移出检索）", self.overdue),
            ("90 天未被使用（建议退役）", self.unused),
            ("待确认的候选卡", self.candidates),
        ]
        out = ["# 记忆审计报告"]
        for title, items in sections:
            if items:
                out.append(f"\n## {title}（{len(items)}）")
                out.extend(f"- {item}" for item in items)
        if len(out) == 1:
            out.append("\n一切正常。")
        out.append(f"\n常驻上下文约 {self.hot_tokens} tokens（热门区预算 {hot.HOT_BUDGET}）。")
        return "\n".join(out)


def _last_review_ts() -> str:
    marks = [e["ts"] for e in store.read_log(store.personal_root(), "audit.jsonl") if e.get("action") == REVIEW_MARK]
    return max(marks, default="")


def mark_reviewed() -> None:
    store.append_log(store.personal_root(), "audit.jsonl", {"action": REVIEW_MARK})


def _next_id(layer: store.Layer, card_id: str) -> str:
    base = re.sub(r"-v\d+$", "", card_id)
    n = 2
    while store.id_exists(layer, f"{base}-v{n}"):
        n += 1
    return f"{base}-v{n}"


def _reverify(layer: store.Layer, card: C.Card, cwd: Path, today: date) -> str | None:
    meta = card.meta
    tag = f"{layer.name}:{card.id}"
    try:
        output = safety.run_verify(str(meta["verify"]["cmd"]))
    except (safety.VerifyRejected, safety.VerifyFailed) as exc:
        lifecycle.mark_stale(layer, card, f"verify failed: {exc}")
        return f"{tag} 验证命令不可用，已标为失效（{exc}）"
    if output == str(meta["value"]):
        meta["last_verified"] = today
        store.write_card(layer, card, "cards")
        return None
    new_id = _next_id(layer, card.id)
    new_meta = {k: v for k, v in meta.items() if k not in ("review_after", "last_verified")}
    new_meta.update({
        "id": new_id,
        "value": output,
        "status": "candidate",
        "supersedes": [card.id],
        "superseded_by": None,
        "needs_review": False,
        "created": today,
        "evidence": [{"source": f"cmd-output@{today.isoformat()}", "excerpt": output, "sha": C.excerpt_sha(output)}],
    })
    new_card = C.Card(meta=new_meta, body=card.body)
    C.apply_defaults(new_card.meta, today)
    store.write_card(layer, new_card, "candidates")
    store.audit(layer, "candidate", new_id, subject=meta["subject"])
    result = lifecycle.publish(new_id, cwd, today, auto=True)
    if result.ok:
        return f"{tag} → {new_id}：值从 {meta['value']} 变为 {output}，已自动替代"
    lifecycle.mark_stale(layer, card, f"value changed to {output!r}")
    return f"{tag} 值变为 {output}，新卡 {new_id} 未通过校验（{'; '.join(result.errors)}），旧卡已标为失效，新卡待审"


def conflicts(layer: store.Layer) -> list[str]:
    published = [c for c in store.list_cards(layer) if c.meta.get("status") == "published"]
    found = []
    for i, a in enumerate(published):
        for b in published[i + 1:]:
            if a.meta["subject"] == b.meta["subject"] and gate.scope_overlaps(str(a.meta["scope"]), str(b.meta["scope"])):
                found.append(f"{layer.name}:{a.meta['subject']}（{a.id} 与 {b.id}）")
    return found


def run(cwd: Path, today: date) -> Report:
    report = Report()
    last_review = _last_review_ts()
    used = recall.usage_counts(datetime.combine(today - timedelta(days=UNUSED_DAYS), datetime.min.time()))
    for layer in store.layers(cwd):
        for card in store.list_cards(layer):
            meta = card.meta
            tag = f"{layer.name}:{card.id}"
            if meta.get("status") != "published":
                continue
            if meta["type"] == "location" and not C.expand_path(meta["path"]).exists():
                lifecycle.mark_stale(layer, card, "path missing")
                report.stale.append(f"{tag}（路径不存在：{meta['path']}）")
                continue
            if meta["type"] == "fact" and meta.get("verify"):
                line = _reverify(layer, card, cwd, today)
                if line:
                    report.reverified.append(line)
                    continue
            review_after = C.as_date(meta.get("review_after"))
            if review_after and review_after + timedelta(days=C.OVERDUE_GRACE_DAYS) < today:
                report.overdue.append(tag)
            elif review_after and review_after <= today:
                report.due.append(tag)
            if C.as_date(meta["created"]) <= today - timedelta(days=UNUSED_DAYS) and not used[card.id]:
                report.unused.append(tag)
            if meta.get("needs_review"):
                report.needs_review.append(tag)
        report.conflicts.extend(conflicts(layer))
        report.candidates.extend(f"{layer.name}:{c.id}" for c in store.list_cards(layer, "candidates"))
        report.auto_published.extend(
            f"{layer.name}:{e['id']}"
            for e in store.read_log(layer.root, "audit.jsonl")
            if e.get("action") == "publish" and e.get("mode") == "auto" and e["ts"] > last_review
        )
    report.hot_tokens = hot.estimate_tokens(hot.render(cwd, today))
    return report

from datetime import date

from factory import card_text, put_card
from memlib import audit, lifecycle, safety, store

TODAY = date(2026, 12, 4)


def personal(env):
    return store.get_layer("personal", env.project)


def location(path, **extra):
    return dict(id="loc-cfg", type="location", subject="config.app", path=str(path), kind="config", origin="user-directed", **extra)


def test_missing_location_goes_stale(env):
    target = env.tmp / "cfg.ini"
    target.write_text("x", encoding="utf-8")
    put_card(personal(env), **location(target))
    target.unlink()
    report = audit.run(env.project, TODAY)
    assert any("loc-cfg" in line and "路径不存在" in line for line in report.stale)
    assert store.find_card(personal(env), "loc-cfg", "cards").meta["status"] == "stale"


def test_changed_fact_auto_supersedes(env):
    flag = env.tmp / "flag"
    flag.write_text("x", encoding="utf-8")
    put_card(personal(env), id="fact-flag", type="fact", subject="env.flag", value="True",
             verify={"cmd": f"Test-Path {flag}", "expect": "^(True|False)$"})
    flag.unlink()
    report = audit.run(env.project, TODAY)
    assert any("fact-flag-v2" in line for line in report.reverified)
    assert store.find_card(personal(env), "fact-flag-v2", "cards").meta["value"] == "False"
    assert store.find_card(personal(env), "fact-flag", "archive").meta["superseded_by"] == "fact-flag-v2"


def test_changed_fact_failing_expect_waits_for_review(env):
    flag = env.tmp / "flag"
    flag.write_text("x", encoding="utf-8")
    put_card(personal(env), id="fact-flag", type="fact", subject="env.flag", value="True",
             verify={"cmd": f"Test-Path {flag}", "expect": "^True$"})
    flag.unlink()
    report = audit.run(env.project, TODAY)
    assert any("待审" in line for line in report.stale)
    assert store.find_card(personal(env), "fact-flag", "cards").meta["status"] == "stale"
    assert store.find_card(personal(env), "fact-flag-v2", "candidates") is not None


def test_unavailable_verify_command_goes_stale(env):
    put_card(personal(env), id="fact-tool", type="fact", subject="env.tool", value="1.0",
             verify={"cmd": "zz-missing-tool-xyz --version", "expect": ".+"})
    report = audit.run(env.project, TODAY)
    assert any("fact-tool" in line and "验证命令不可用" in line for line in report.stale)
    assert store.find_card(personal(env), "fact-tool", "cards").meta["status"] == "stale"


def test_transient_verify_failure_leaves_card_alone(env, monkeypatch):
    def timeout(cmd):
        raise safety.VerifyFailed("timed out after 5.0s")

    monkeypatch.setattr(audit.safety, "run_verify", timeout)
    put_card(personal(env), id="fact-tool", type="fact", subject="env.tool", value="1.0",
             verify={"cmd": "python --version", "expect": ".+"})
    report = audit.run(env.project, TODAY)
    assert any("fact-tool" in line and "验证暂时失败" in line for line in report.reverified)
    assert report.stale == []
    assert store.find_card(personal(env), "fact-tool", "cards").meta["status"] == "published"


def test_unchanged_fact_is_recorded_but_not_reported(env):
    flag = env.tmp / "flag"
    flag.write_text("x", encoding="utf-8")
    put_card(personal(env), id="fact-flag", type="fact", subject="env.flag", value="True",
             verify={"cmd": f"Test-Path {flag}", "expect": "^(True|False)$"})
    report = audit.run(env.project, TODAY)
    assert store.find_card(personal(env), "fact-flag", "cards").meta["status"] == "published"
    log = store.read_log(personal(env).root, "audit.jsonl")
    assert any(e["action"] == "reverify" and e["id"] == "fact-flag" for e in log)
    assert "fact-flag" not in report.render()


def test_one_bad_card_does_not_abort_audit(env, monkeypatch):
    def boom(value):
        raise ValueError("bad path")

    monkeypatch.setattr(audit.C, "expand_path", boom)
    put_card(personal(env), **location(env.tmp / "cfg.ini"))
    put_card(personal(env), id="pitfall-b", subject="b", created="2026-09-01")
    report = audit.run(env.project, TODAY)
    assert any("personal:loc-cfg" in line and "bad path" in line for line in report.errors)
    assert "personal:pitfall-b" in report.due
    assert "## 审计出错" in report.render()


def test_due_overdue_unused_and_flags(env):
    put_card(personal(env), id="pitfall-a", subject="a", created="2026-01-01")
    put_card(personal(env), id="pitfall-b", subject="b", created="2026-09-01")
    put_card(personal(env), id="pitfall-c", subject="c", needs_review=True)
    report = audit.run(env.project, TODAY)
    assert "personal:pitfall-a" in report.overdue
    assert "personal:pitfall-a" in report.unused
    assert "personal:pitfall-b" in report.due
    assert "personal:pitfall-c" in report.needs_review
    assert "# 记忆审计报告" in report.render()


def test_auto_published_listed_until_reviewed(env):
    target = env.tmp / "cfg.ini"
    target.write_text("x", encoding="utf-8")
    lifecycle.add_candidate(card_text(body="应用配置在这里。", **location(target)), env.project, TODAY)
    assert lifecycle.publish("loc-cfg", env.project, TODAY, auto=True).ok
    assert "personal:loc-cfg" in audit.run(env.project, TODAY).auto_published
    audit.mark_reviewed()
    assert audit.run(env.project, TODAY).auto_published == []


def test_conflicts_reported(env):
    put_card(personal(env), id="pitfall-x1", subject="same")
    put_card(personal(env), id="pitfall-x2", subject="same")
    assert audit.conflicts(personal(env))

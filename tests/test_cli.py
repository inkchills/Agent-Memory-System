from factory import card_text, put_card
from memlib import cli, inbox, store


def run(capsys, *argv):
    code = cli.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_full_flow(env, capsys):
    source = env.tmp / "card.md"
    source.write_text(card_text(), encoding="utf-8")
    assert run(capsys, "candidate", "add", str(source))[0] == 0
    code, out, _ = run(capsys, "publish", "pitfall-ps-utf8")
    assert code == 0 and "published" in out
    _, out, _ = run(capsys, "recall", "powershell")
    assert "UTF8" in out

    secret = env.tmp / "openai.env"
    secret.write_text("x", encoding="utf-8")
    loc = env.tmp / "loc.md"
    loc.write_text(card_text(body="需要 OpenAI Key 时从该路径读取。", id="loc-openai-key", type="location",
                             subject="secret.openai-api-key", triggers=["openai", "密钥"], path=str(secret),
                             kind="secret", origin="user-directed"), encoding="utf-8")
    assert run(capsys, "candidate", "add", str(loc))[0] == 0
    assert run(capsys, "publish", "--auto", "loc-openai-key")[0] == 0
    _, out, _ = run(capsys, "recall", "openai")
    assert f"secret.openai-api-key → {secret}" in out

    secret.unlink()
    _, out, _ = run(capsys, "audit")
    assert "路径不存在" in out
    _, out, _ = run(capsys, "recall", "openai")
    assert "没有匹配的记忆" in out


def test_publish_failure_exit_code(env, capsys):
    source = env.tmp / "card.md"
    source.write_text(card_text(body="一。二。三。四。五。六。"), encoding="utf-8")
    run(capsys, "candidate", "add", str(source))
    code, _, err = run(capsys, "publish", "pitfall-ps-utf8")
    assert code == 1 and "sentences" in err


def test_unknown_candidate(env, capsys):
    code, _, err = run(capsys, "publish", "nope-card")
    assert code == 1 and err.startswith("error:")


def test_retire_rejects_traversal_id(env, capsys):
    victim = env.personal.parent / "victim.md"
    victim.write_text(card_text(id="victim-card", subject="victim"), encoding="utf-8")
    code, _, err = run(capsys, "retire", "../../victim")
    assert code == 1 and err.startswith("error:") and "invalid card id" in err
    assert victim.exists()


def test_card_missing_scope_does_not_break_recall(env, capsys):
    layer = store.get_layer("personal", env.project)
    put_card(layer)
    broken = put_card(layer, id="pitfall-broken", subject="powershell.broken")
    del broken.meta["scope"]
    store.write_card(layer, broken, "cards")
    code, out, _ = run(capsys, "recall", "powershell")
    assert code == 0 and "UTF8" in out
    code, out, _ = run(capsys, "lint")
    assert code == 1 and "pitfall-broken.md: missing field: scope" in out


def test_candidate_add_reports_undecodable_file(env, capsys):
    source = env.tmp / "utf16.md"
    source.write_text(card_text(), encoding="utf-16")
    code, _, err = run(capsys, "candidate", "add", str(source))
    assert code == 1 and err.startswith("error:")


def test_candidate_add_reports_malformed_yaml(env, capsys):
    source = env.tmp / "bad.md"
    source.write_text("---\nid: [unclosed\n---\n正文。\n", encoding="utf-8")
    code, _, err = run(capsys, "candidate", "add", str(source))
    assert code == 1 and err.startswith("error:")


def test_inbox_done_passes_reason(env, capsys):
    inbox.add("a.jsonl", "c1", "x")
    code, out, _ = run(capsys, "inbox", "done", "a.jsonl", "--reason", "nothing to keep")
    assert code == 0 and "removed" in out
    [line] = [e for e in store.read_log(env.personal, "audit.jsonl") if e.get("action") == "inbox-done"]
    assert line["transcript"] == "a.jsonl" and line["reason"] == "nothing to keep"


def test_inbox_done_default_reason(env, capsys):
    inbox.add("a.jsonl", "c1", "x")
    assert run(capsys, "inbox", "done", "a.jsonl")[0] == 0
    assert [e["reason"] for e in store.read_log(env.personal, "audit.jsonl") if e.get("action") == "inbox-done"] == ["done"]


def test_hot_and_lint(env, capsys):
    code, out, _ = run(capsys, "hot")
    assert code == 0 and "[memory]" in out and "tokens" in out
    assert run(capsys, "lint")[0] == 0

from datetime import date

from factory import card_text, put_card
from memlib import cards as C
from memlib import gate, safety, store

TODAY = date(2026, 12, 4)


def make(env, **meta):
    card = C.parse(card_text(**meta))
    C.apply_defaults(card.meta, TODAY)
    layer = store.get_layer(C.layer_for_scope(card.meta["scope"]), env.project)
    return card, layer


def errors_of(card, layer, auto=False):
    return gate.check(card, layer, auto=auto).errors


def test_valid_pitfall_passes(env):
    card, layer = make(env)
    assert gate.check(card, layer).ok


def test_pitfall_cannot_auto_publish(env):
    card, layer = make(env)
    assert any("cannot be auto-published" in e for e in errors_of(card, layer, auto=True))


def test_too_many_sentences(env):
    card, layer = make(env, body="一。二。三。四。五。六。")
    assert any("sentences" in e for e in errors_of(card, layer))


def test_secret_value_rejected(env):
    card, layer = make(env, body="用这个 key：sk-abcdefghijklmnopqrstuvwx。")
    assert any("possible secret" in e for e in errors_of(card, layer))


def test_wrong_layer(env):
    card, _ = make(env)
    project = store.get_layer("project", env.project)
    assert any("belongs to the personal layer" in e for e in errors_of(card, project))


def test_evidence_sha_mismatch(env):
    card, layer = make(env, evidence=[{"source": "transcript:x#L1", "excerpt": "原文", "sha": "000000000000"}])
    assert any("sha mismatch" in e for e in errors_of(card, layer))


def test_conflict_requires_supersedes(env):
    layer = store.get_layer("personal", env.project)
    put_card(layer, id="pitfall-old")
    card, _ = make(env)
    assert any("pitfall-old" in e for e in errors_of(card, layer))
    card, _ = make(env, supersedes=["pitfall-old"])
    assert gate.check(card, layer).ok


def test_scope_overlaps():
    assert gate.scope_overlaps("project", "src/**")
    assert gate.scope_overlaps("src/**", "src/api/**")
    assert not gate.scope_overlaps("src/api/**", "docs/**")


def test_location_rules(env):
    target = env.tmp / "openai.env"
    target.write_text("x", encoding="utf-8")
    loc = dict(id="loc-openai", type="location", subject="secret.openai", path=str(target), kind="secret", origin="user-directed")
    card, layer = make(env, **loc)
    assert gate.check(card, layer, auto=True).ok
    card, layer = make(env, **{**loc, "scope": "project"})
    assert any("personal layer" in e for e in errors_of(card, layer, auto=True))
    card, layer = make(env, **{**loc, "path": str(env.tmp / "missing.env")})
    assert any("path does not exist" in e for e in errors_of(card, layer, auto=True))


def test_fact_verify(env):
    output = safety.run_verify("python --version")
    fact = dict(id="fact-python", type="fact", subject="tool.python.version", value=output,
                verify={"cmd": "python --version", "expect": "^Python 3"})
    card, layer = make(env, **fact)
    assert gate.check(card, layer, auto=True).ok
    card, layer = make(env, **{**fact, "value": "Python 2.7.0"})
    assert any("verify output" in e for e in errors_of(card, layer, auto=True))
    card, layer = make(env, **{k: v for k, v in fact.items() if k != "verify"})
    assert any("need verify" in e for e in errors_of(card, layer, auto=True))


def test_procedure_missing_path_is_warning(env):
    card, layer = make(env, type="procedure", body="先运行 `C:\\nope\\missing.ps1` 再构建。")
    result = gate.check(card, layer)
    assert result.ok and result.warnings

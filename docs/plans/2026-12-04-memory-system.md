# memory-system Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a layered, gated, auditable long-term memory for Cursor agents: a `memctl` CLI over two file-based layers, a `sessionStart` hook that injects a ~450-token usage note + hot set, a `stop` hook that distills on signals or queues transcripts, and a maintenance skill.

**Architecture:** All deterministic logic lives in a small Python package `scripts/memlib/` (cards → store → safety → gate → recall → hot → lifecycle → audit, plus signals/inbox for hooks). `scripts/memctl.py` is the CLI entry; `scripts/hooks/*.py` call the library directly. Cards are markdown files with YAML front matter; logs are jsonl; the personal layer is a git repo.

**Tech Stack:** Python 3.11, PyYAML 6 (already installed), pytest (dev only), git, Cursor hooks (`sessionStart`, `stop`).

**Spec:** `docs/specs/2026-12-04-memory-system-design.md`

## Global Constraints

- Repo root: `C:/Users/liaodingsen.CES/.cursor/skills/memory-system`. All paths below are relative to it. Run tests from the repo root with `python -m pytest`.
- Python ≥ 3.11. Runtime third-party dependency: PyYAML only. pytest is dev-only.
- Every file read/write passes `encoding="utf-8"` explicitly.
- Never use `shell=True`. The only code that runs external commands for verification is `safety.run_verify`.
- Hook scripts never raise and always exit 0; they print `json.dumps(obj, ensure_ascii=True)`.
- Overrides for tests: `MEMORY_HOME` (personal layer root, default `~/.cursor/memory`), `MEMCTL_TODAY` (ISO date).
- Constants (verbatim from spec): hot budget 300 tokens; recall default limit 8; body ≤ 5 sentences; overdue grace 30 days; unused threshold 90 days; inbox retention 30 days; verify timeout 5 s; review days preference 180 / procedure 90 / pitfall 90 / fact 60 / decision none / location none.
- Error strings raised/returned by the library are English (tests match on them); user-facing reports (`audit`, `hot`, recall "no match") are Chinese.
- Commit after every task.

## File Structure

```
.gitignore
pytest.ini
SKILL.md                          # maintenance skill (Task 12)
scripts/
  memctl.py                       # CLI entry (Task 10)
  memlib/
    __init__.py
    clock.py                      # today()/now() with test override
    cards.py                      # card parse/dump/defaults/schema
    store.py                      # layers, card files, jsonl logs, git
    safety.py                     # secret scan, verify allowlist
    gate.py                       # publish-time hard checks
    recall.py                     # search, ranking, usage log
    hot.py                        # usage note + hot set within budget
    lifecycle.py                  # candidate/publish/reject/supersede/retire/pin/renew/demote/flag/stale
    audit.py                      # report + deterministic expiry
    signals.py                    # transcript parsing + signal detection
    inbox.py                      # transcript queue
    cli.py                        # argparse front end
  hooks/
    session_start_hook.py
    stop_hook.py
tests/
  conftest.py
  factory.py
  test_cards.py  test_store.py  test_safety.py  test_gate.py  test_recall.py
  test_hot.py    test_lifecycle.py  test_audit.py  test_signals.py  test_inbox.py
  test_cli.py    test_hooks.py
```

---

### Task 1: Scaffold, clock and card model

**Files:**
- Create: `.gitignore`, `pytest.ini`, `scripts/memlib/__init__.py`, `scripts/memlib/clock.py`, `scripts/memlib/cards.py`
- Test: `tests/conftest.py`, `tests/factory.py`, `tests/test_cards.py`

**Interfaces:**
- Produces:
  - `clock.now() -> datetime`, `clock.today() -> date`, `clock.now_iso() -> str`
  - `cards.CardError`, `cards.Card(meta: dict, body: str, path: Path | None)` with `.id`
  - `cards.parse(text, path=None) -> Card`, `cards.dump(card) -> str`, `cards.load(path) -> Card`
  - `cards.as_date(v) -> date | None`, `cards.excerpt_sha(text) -> str` (sha256 hex, first 12)
  - `cards.apply_defaults(meta, today) -> dict`, `cards.validate_schema(card) -> list[str]`
  - `cards.layer_for_scope(scope) -> "personal" | "project"`
  - `cards.sentence_count(body) -> int`, `cards.first_sentence(body, limit=80) -> str`, `cards.expand_path(p) -> Path`
  - constants `TYPES, STATUSES, CONFIDENCES, LOCATION_KINDS, ORIGINS, REVIEW_DAYS, OVERDUE_GRACE_DAYS`
  - test helpers `factory.card_text(body=..., **meta) -> str`, `factory.put_card(layer, sub="cards", body=..., **meta) -> Card`, `factory.write_transcript(path, turns)`; fixture `env` with `.tmp`, `.personal`, `.project`

- [ ] **Step 1: Install pytest and create scaffold files**

Run: `python -m pip install pytest`
Expected: `Successfully installed pytest-...` (or "Requirement already satisfied").

`.gitignore`:

```
__pycache__/
.pytest_cache/
```

`pytest.ini`:

```ini
[pytest]
testpaths = tests
addopts = -q
```

`scripts/memlib/__init__.py`:

```python
"""Library behind memctl and the memory hooks."""
```

- [ ] **Step 2: Write test helpers**

`tests/conftest.py`:

```python
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


@pytest.fixture
def env(tmp_path, monkeypatch):
    from memlib import store

    personal = tmp_path / "home" / ".cursor" / "memory"
    project = tmp_path / "proj"
    monkeypatch.setenv("MEMORY_HOME", str(personal))
    monkeypatch.setenv("MEMCTL_TODAY", "2026-12-04")
    store.init_layer(personal, git=False)
    store.init_layer(project / ".cursor" / "memory", git=False)
    monkeypatch.chdir(project)
    return SimpleNamespace(tmp=tmp_path, personal=personal, project=project)
```

`tests/factory.py`:

```python
import json
from datetime import date

import yaml

DEFAULT_BODY = "在 PowerShell 输出中文前先设 UTF8，否则会乱码。"


def card_text(body=DEFAULT_BODY, **meta):
    base = {
        "id": "pitfall-ps-utf8",
        "type": "pitfall",
        "scope": "global",
        "subject": "powershell.output-encoding",
        "triggers": ["powershell", "乱码"],
        "status": "candidate",
        "confidence": "high",
        "evidence": [{"source": "transcript:abc#L1-L2", "excerpt": "记住先设 UTF8"}],
        "created": "2026-12-01",
    }
    base.update(meta)
    front = yaml.safe_dump(base, allow_unicode=True, sort_keys=False)
    return f"---\n{front}---\n{body}\n"


def put_card(layer, sub="cards", body=DEFAULT_BODY, **meta):
    from memlib import cards as C
    from memlib import store

    meta.setdefault("status", "published" if sub == "cards" else "candidate")
    card = C.parse(card_text(body=body, **meta))
    C.apply_defaults(card.meta, date(2026, 12, 4))
    store.write_card(layer, card, sub)
    return card


def write_transcript(path, turns):
    with path.open("w", encoding="utf-8") as handle:
        for role, text in turns:
            if role == "user":
                text = f"<timestamp>x</timestamp>\n<user_query>\n{text}\n</user_query>"
            record = {"role": role, "message": {"content": [{"type": "text", "text": text}]}}
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
```

- [ ] **Step 3: Write the failing card tests**

`tests/test_cards.py`:

```python
from datetime import date

import pytest

from factory import card_text
from memlib import cards as C

TODAY = date(2026, 12, 4)


def test_parse_dump_roundtrip():
    card = C.parse(card_text())
    again = C.parse(C.dump(card))
    assert again.meta == card.meta
    assert again.body == card.body
    assert again.id == "pitfall-ps-utf8"


def test_parse_rejects_missing_front_matter():
    with pytest.raises(C.CardError):
        C.parse("no front matter")


def test_apply_defaults_fills_review_and_sha():
    card = C.parse(card_text(created="2026-12-01"))
    C.apply_defaults(card.meta, TODAY)
    assert card.meta["review_after"] == date(2027, 3, 1)
    assert card.meta["evidence"][0]["sha"] == C.excerpt_sha("记住先设 UTF8")
    assert card.meta["pinned"] is False
    assert card.meta["needs_review"] is False


def test_location_has_no_review_after():
    card = C.parse(card_text(type="location", path="~/x", kind="config", origin="user-directed"))
    C.apply_defaults(card.meta, TODAY)
    assert card.meta["review_after"] is None


def test_validate_schema_ok():
    card = C.parse(card_text())
    C.apply_defaults(card.meta, TODAY)
    assert C.validate_schema(card) == []


@pytest.mark.parametrize(
    "override, message",
    [
        ({"id": "Bad ID"}, "invalid id"),
        ({"type": "rumor"}, "invalid type"),
        ({"evidence": []}, "missing field: evidence"),
        ({"type": "location"}, "location card needs path"),
        ({"type": "fact", "verify": {"cmd": "node --version"}}, "fact verify needs"),
    ],
)
def test_validate_schema_errors(override, message):
    card = C.parse(card_text(**override))
    C.apply_defaults(card.meta, TODAY)
    assert any(message in error for error in C.validate_schema(card))


def test_sentence_helpers():
    body = "先设 UTF8。再运行 node v20.19.5 的脚本。Done. 最后检查！"
    assert C.sentence_count(body) == 4
    assert C.first_sentence(body) == "先设 UTF8。"
    assert C.first_sentence("长" * 100).endswith("…")
    assert len(C.first_sentence("长" * 100)) == 80


def test_layer_for_scope():
    assert C.layer_for_scope("global") == "personal"
    assert C.layer_for_scope("project") == "project"
    assert C.layer_for_scope("src/api/**") == "project"
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `python -m pytest tests/test_cards.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'memlib.cards'`.

- [ ] **Step 5: Implement clock and cards**

`scripts/memlib/clock.py`:

```python
"""Wall clock with an override so tests and audits can pin the date."""
from __future__ import annotations

import os
from datetime import date, datetime


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def today() -> date:
    override = os.environ.get("MEMCTL_TODAY")
    return date.fromisoformat(override) if override else now().date()


def now_iso() -> str:
    return now().isoformat()
```

`scripts/memlib/cards.py`:

```python
"""Card model: parse, serialize, defaults and schema validation."""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

TYPES = ("preference", "procedure", "pitfall", "fact", "decision", "location")
STATUSES = ("candidate", "published", "superseded", "retired", "stale")
CONFIDENCES = ("high", "medium", "low")
LOCATION_KINDS = ("secret", "config", "log", "data", "docs", "tool")
ORIGINS = ("user-directed", "agent-found")
REVIEW_DAYS = {"preference": 180, "procedure": 90, "pitfall": 90, "fact": 60}
OVERDUE_GRACE_DAYS = 30
REQUIRED = ("id", "type", "scope", "subject", "triggers", "status", "confidence", "evidence", "created")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
FRONT_MATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.S)
SENTENCE_END_RE = re.compile(r"[。！？!?]+|\.(?=\s|$)")


class CardError(Exception):
    pass


@dataclass
class Card:
    meta: dict
    body: str
    path: Path | None = None

    @property
    def id(self) -> str:
        return str(self.meta.get("id", ""))


def parse(text: str, path: Path | None = None) -> Card:
    match = FRONT_MATTER_RE.match(text.lstrip("\ufeff"))
    if not match:
        raise CardError("card must start with YAML front matter between --- lines")
    meta = yaml.safe_load(match.group(1)) or {}
    if not isinstance(meta, dict):
        raise CardError("front matter must be a mapping")
    return Card(meta=meta, body=match.group(2).strip(), path=path)


def dump(card: Card) -> str:
    front = yaml.safe_dump(card.meta, allow_unicode=True, sort_keys=False).strip()
    return f"---\n{front}\n---\n{card.body.strip()}\n"


def load(path: Path) -> Card:
    return parse(path.read_text(encoding="utf-8"), path)


def as_date(value) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def excerpt_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def apply_defaults(meta: dict, today: date) -> dict:
    meta.setdefault("status", "candidate")
    meta.setdefault("confidence", "medium")
    meta.setdefault("pinned", False)
    meta.setdefault("publish_mode", "manual")
    meta.setdefault("supersedes", [])
    meta.setdefault("superseded_by", None)
    meta.setdefault("needs_review", False)
    meta.setdefault("created", today)
    meta.setdefault("last_verified", meta["created"])
    if "review_after" not in meta:
        days = REVIEW_DAYS.get(meta.get("type"))
        meta["review_after"] = as_date(meta["created"]) + timedelta(days=days) if days else None
    for evidence in meta.get("evidence") or []:
        if isinstance(evidence, dict) and evidence.get("excerpt") and not evidence.get("sha"):
            evidence["sha"] = excerpt_sha(str(evidence["excerpt"]))
    return meta


def validate_schema(card: Card) -> list[str]:
    meta = card.meta
    errors = [f"missing field: {key}" for key in REQUIRED if meta.get(key) in (None, "", [])]
    if errors:
        return errors
    if not ID_RE.match(str(meta["id"])):
        errors.append(f"invalid id: {meta['id']}")
    if meta["type"] not in TYPES:
        errors.append(f"invalid type: {meta['type']}")
    if meta["status"] not in STATUSES:
        errors.append(f"invalid status: {meta['status']}")
    if meta["confidence"] not in CONFIDENCES:
        errors.append(f"invalid confidence: {meta['confidence']}")
    if not isinstance(meta["triggers"], list) or not all(isinstance(t, str) and t for t in meta["triggers"]):
        errors.append("triggers must be a list of non-empty strings")
    evidence = meta["evidence"]
    if not isinstance(evidence, list) or not all(isinstance(e, dict) and e.get("source") and e.get("excerpt") for e in evidence):
        errors.append("evidence entries need source and excerpt")
    if meta["type"] == "location":
        if not meta.get("path"):
            errors.append("location card needs path")
        if meta.get("kind") not in LOCATION_KINDS:
            errors.append(f"location kind must be one of {', '.join(LOCATION_KINDS)}")
        if meta.get("origin") not in ORIGINS:
            errors.append(f"location origin must be one of {', '.join(ORIGINS)}")
    if meta["type"] == "fact" and meta.get("verify") is not None:
        verify = meta["verify"]
        if not isinstance(verify, dict) or not verify.get("cmd") or not verify.get("expect") or meta.get("value") is None:
            errors.append("fact verify needs cmd, expect and value")
    if not card.body.strip():
        errors.append("empty body")
    return errors


def layer_for_scope(scope: str) -> str:
    return "personal" if scope == "global" else "project"


def _flatten(body: str) -> str:
    return " ".join(body.split())


def sentence_count(body: str) -> int:
    return len([part for part in SENTENCE_END_RE.split(_flatten(body)) if part.strip()])


def first_sentence(body: str, limit: int = 80) -> str:
    text = _flatten(body)
    match = SENTENCE_END_RE.search(text)
    sentence = text[: match.end()] if match else text
    return sentence if len(sentence) <= limit else sentence[: limit - 1] + "…"


def expand_path(value) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(value))))
```

Note: `first_sentence` on `"先设 UTF8。…"` — `SENTENCE_END_RE` matches `。` first, `match.end()` includes it.

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m pytest tests/test_cards.py -v`
Expected: all PASS.

- [ ] **Step 7: Commit**

```bash
git add .gitignore pytest.ini scripts/memlib tests
git commit -m "feat: card model and test scaffold"
```

---

### Task 2: Store — layers, card files, logs, git

**Files:**
- Create: `scripts/memlib/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: `cards.load/dump/Card/CardError`, `clock.now_iso`
- Produces:
  - `store.StoreError`, `store.Layer(name, root, project_root=None)` with `.dir(sub) -> Path`
  - `store.SUBDIRS = ("cards", "candidates", "archive")`
  - `store.personal_root() -> Path`, `store.find_project_root(start) -> Path | None`
  - `store.layers(cwd=None) -> list[Layer]` (project first, then personal), `store.get_layer(name, cwd=None) -> Layer`
  - `store.init_layer(root, git: bool)`
  - `store.list_cards(layer, sub="cards", errors=None) -> list[Card]`, `store.find_card(layer, id, sub) -> Card | None`
  - `store.write_card(layer, card, sub) -> Path`, `store.remove_card(layer, id, sub)`, `store.id_exists(layer, id) -> bool`
  - `store.append_log(root, name, entry)` (adds `ts`), `store.read_log(root, name) -> list[dict]`, `store.write_log(root, name, entries)`
  - `store.audit(layer, action, card_id, **extra)`, `store.git_commit(layer, message)`

- [ ] **Step 1: Write the failing tests**

`tests/test_store.py`:

```python
import pytest

from factory import card_text
from memlib import cards as C
from memlib import store


def test_layers_project_first(env):
    assert [layer.name for layer in store.layers(env.project)] == ["project", "personal"]
    nested = env.project / "src" / "deep"
    nested.mkdir(parents=True)
    assert store.layers(nested)[0].project_root == env.project.resolve()


def test_no_project_layer_outside_projects(env):
    other = env.tmp / "elsewhere"
    other.mkdir()
    assert [layer.name for layer in store.layers(other)] == ["personal"]
    with pytest.raises(store.StoreError):
        store.get_layer("project", other)


def test_personal_memory_is_never_a_project(env):
    home = env.personal.parent.parent
    assert [layer.name for layer in store.layers(home)] == ["personal"]


def test_write_find_remove_card(env):
    layer = store.get_layer("personal", env.project)
    card = C.parse(card_text())
    store.write_card(layer, card, "candidates")
    assert store.find_card(layer, card.id, "candidates").meta["subject"] == "powershell.output-encoding"
    assert store.id_exists(layer, card.id)
    store.remove_card(layer, card.id, "candidates")
    assert not store.id_exists(layer, card.id)


def test_list_cards_collects_broken_files(env):
    layer = store.get_layer("personal", env.project)
    (layer.dir("cards") / "broken.md").write_text("not a card", encoding="utf-8")
    errors = []
    assert store.list_cards(layer, errors=errors) == []
    assert errors and "broken.md" in errors[0]


def test_logs_append_read_write(env):
    store.append_log(env.personal, "audit.jsonl", {"action": "x", "note": "中文"})
    entries = store.read_log(env.personal, "audit.jsonl")
    assert entries[-1]["note"] == "中文" and "ts" in entries[-1]
    store.write_log(env.personal, "audit.jsonl", [])
    assert store.read_log(env.personal, "audit.jsonl") == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_store.py -v`
Expected: FAIL with `ImportError: cannot import name 'store'`.

- [ ] **Step 3: Implement store**

`scripts/memlib/store.py`:

```python
"""Memory layers on disk: discovery, card files, jsonl logs and git."""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import cards as C
from . import clock

SUBDIRS = ("cards", "candidates", "archive")


class StoreError(Exception):
    pass


@dataclass(frozen=True)
class Layer:
    name: str
    root: Path
    project_root: Path | None = None

    def dir(self, sub: str) -> Path:
        return self.root / sub


def personal_root() -> Path:
    override = os.environ.get("MEMORY_HOME")
    return Path(override) if override else Path.home() / ".cursor" / "memory"


def find_project_root(start: Path) -> Path | None:
    personal_roots = {personal_root().resolve(), (Path.home() / ".cursor" / "memory").resolve()}
    start = Path(start).resolve()
    for directory in (start, *start.parents):
        candidate = directory / ".cursor" / "memory"
        if candidate.is_dir() and candidate.resolve() not in personal_roots:
            return directory
    return None


def layers(cwd: Path | None = None) -> list[Layer]:
    found = []
    project = find_project_root(cwd or Path.cwd())
    if project is not None:
        found.append(Layer("project", project / ".cursor" / "memory", project))
    found.append(Layer("personal", personal_root()))
    return found


def get_layer(name: str, cwd: Path | None = None) -> Layer:
    for layer in layers(cwd):
        if layer.name == name:
            return layer
    raise StoreError("no project memory here; run `memctl init --project` in the project root first")


def init_layer(root: Path, git: bool) -> None:
    for sub in SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)
    if git and not (root / ".git").exists():
        subprocess.run(["git", "init", "-q", str(root)], check=False)


def list_cards(layer: Layer, sub: str = "cards", errors: list[str] | None = None) -> list[C.Card]:
    directory = layer.dir(sub)
    if not directory.is_dir():
        return []
    result = []
    for path in sorted(directory.glob("*.md")):
        try:
            result.append(C.load(path))
        except (C.CardError, yaml.YAMLError) as exc:
            if errors is not None:
                errors.append(f"{path.name}: {exc}")
    return result


def find_card(layer: Layer, card_id: str, sub: str) -> C.Card | None:
    path = layer.dir(sub) / f"{card_id}.md"
    return C.load(path) if path.exists() else None


def write_card(layer: Layer, card: C.Card, sub: str) -> Path:
    directory = layer.dir(sub)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{card.id}.md"
    path.write_text(C.dump(card), encoding="utf-8")
    card.path = path
    return path


def remove_card(layer: Layer, card_id: str, sub: str) -> None:
    (layer.dir(sub) / f"{card_id}.md").unlink(missing_ok=True)


def id_exists(layer: Layer, card_id: str) -> bool:
    return any((layer.dir(sub) / f"{card_id}.md").exists() for sub in SUBDIRS)


def append_log(root: Path, name: str, entry: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    record = {"ts": clock.now_iso(), **entry}
    with (root / name).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def read_log(root: Path, name: str) -> list[dict]:
    path = root / name
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return entries


def write_log(root: Path, name: str, entries: list[dict]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(e, ensure_ascii=False, default=str) + "\n" for e in entries)
    (root / name).write_text(text, encoding="utf-8")


def audit(layer: Layer, action: str, card_id: str, **extra) -> None:
    append_log(layer.root, "audit.jsonl", {"action": action, "id": card_id, **extra})


def git_commit(layer: Layer, message: str) -> None:
    if not (layer.root / ".git").exists():
        return
    subprocess.run(["git", "-C", str(layer.root), "add", "-A"], capture_output=True, check=False)
    subprocess.run(["git", "-C", str(layer.root), "commit", "-q", "-m", message], capture_output=True, check=False)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_store.py tests/test_cards.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/memlib/store.py tests/test_store.py
git commit -m "feat: file-based memory layers and logs"
```

---

### Task 3: Safety — secret scan and verify allowlist

**Files:**
- Create: `scripts/memlib/safety.py`
- Test: `tests/test_safety.py`

**Interfaces:**
- Consumes: `cards.expand_path`
- Produces: `safety.VerifyRejected`, `safety.VerifyFailed`, `safety.scan_secrets(text) -> list[str]` (masked hits), `safety.parse_verify(cmd) -> list[str]`, `safety.run_verify(cmd, timeout=5.0) -> str` (first output line)

- [ ] **Step 1: Write the failing tests**

`tests/test_safety.py`:

```python
import pytest

from memlib import safety


@pytest.mark.parametrize(
    "text",
    [
        "key sk-abcdefghijklmnopqrstuvwx",
        "AKIAABCDEFGHIJKLMNOP",
        "password = hunter22",
        "token: abcd1234",
        "-----BEGIN RSA PRIVATE KEY-----",
        "x Zx8Kq2LmN4pR7sT1vW3yB6dF9hJ0kQ5u y",
    ],
)
def test_scan_flags_secret_shapes(text):
    assert safety.scan_secrets(text)


@pytest.mark.parametrize(
    "text",
    [
        "transcript:aca7ef67-5738-4f32-9233-694c1b86da5b#L1",
        r"E:\debug\ThinkSystemSR6507X06CTO1WW_J3010B65_20260921142035_LTDE2_0_0",
        "kind: secret\norigin: user-directed",
        "从上面的路径读取 OPENAI_API_KEY",
        "subject: secret.openai-api-key",
    ],
)
def test_scan_ignores_safe_text(text):
    assert safety.scan_secrets(text) == []


@pytest.mark.parametrize(
    "cmd",
    ["node --version", "go version", "where python", "which git", "git config --get user.name", r"Test-Path C:\Windows", "port 8080"],
)
def test_allowlist_accepts(cmd):
    assert safety.parse_verify(cmd)


@pytest.mark.parametrize(
    "cmd",
    [
        "node --version | sh",
        "rm -rf /",
        "python -c print(1)",
        "git config user.name x",
        "format --version",
        r"C:\tools\x.exe --version",
        "node --version; calc",
        "port 99999",
        "Test-Path $(calc)",
    ],
)
def test_allowlist_rejects(cmd):
    with pytest.raises(safety.VerifyRejected):
        safety.parse_verify(cmd)


def test_run_verify_python_version():
    assert safety.run_verify("python --version").startswith("Python 3")


def test_run_verify_test_path(tmp_path):
    present = tmp_path / "a.txt"
    present.write_text("x", encoding="utf-8")
    assert safety.run_verify(f"Test-Path {present}") == "True"
    assert safety.run_verify(f"Test-Path {tmp_path / 'missing'}") == "False"


def test_run_verify_missing_tool():
    with pytest.raises(safety.VerifyFailed):
        safety.run_verify("definitely-not-a-tool-xyz --version")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_safety.py -v`
Expected: FAIL with `ImportError: cannot import name 'safety'`.

- [ ] **Step 3: Implement safety**

`scripts/memlib/safety.py`:

```python
"""Secret scanning and the read-only allowlist for fact verification commands."""
from __future__ import annotations

import math
import re
import shlex
import shutil
import socket
import subprocess
from collections import Counter

from . import cards as C

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)\b\s*[:=]\s*['\"]?[^\s'\"`]{4,}"),
)
TOKEN_RE = re.compile(r"[A-Za-z0-9+=_\-]{32,}")
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
FORBIDDEN = set("|&;<>`$\r\n")
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
VERSION_ARGS = ("--version", "version")
DENIED_TOOLS = {"format", "shutdown", "del", "erase", "rm", "rmdir", "rd", "diskpart", "reg", "sc", "taskkill", "cipher", "bcdedit"}
TIMEOUT_SECONDS = 5.0


class VerifyRejected(Exception):
    """The command is not on the read-only allowlist."""


class VerifyFailed(Exception):
    """The command is allowed but did not produce a usable output."""


def _entropy(text: str) -> float:
    counts = Counter(text)
    return -sum(n / len(text) * math.log2(n / len(text)) for n in counts.values())


def _looks_random(token: str) -> bool:
    classes = sum((any(c.islower() for c in token), any(c.isupper() for c in token), any(c.isdigit() for c in token)))
    return classes == 3 and _entropy(token) > 3.5


def _mask(text: str) -> str:
    return text[:4] + "…"


def scan_secrets(text: str) -> list[str]:
    hits = [_mask(m.group(0)) for pattern in SECRET_PATTERNS for m in pattern.finditer(text)]
    cleaned = UUID_RE.sub(" ", text)
    for match in TOKEN_RE.finditer(cleaned):
        start, end = match.span()
        before = cleaned[start - 1] if start else ""
        after = cleaned[end] if end < len(cleaned) else ""
        if before in ("\\", "/") or after in ("\\", "/"):
            continue
        if _looks_random(match.group(0)):
            hits.append(_mask(match.group(0)))
    return hits


def parse_verify(cmd: str) -> list[str]:
    if any(ch in FORBIDDEN for ch in cmd):
        raise VerifyRejected("verify command may not contain shell operators")
    argv = [part.strip("\"'") for part in shlex.split(cmd, posix=False)]
    if len(argv) == 2 and argv[1] in VERSION_ARGS and NAME_RE.match(argv[0]) and argv[0].lower() not in DENIED_TOOLS:
        return argv
    if len(argv) == 2 and argv[0] in ("where", "which") and NAME_RE.match(argv[1]):
        return argv
    if len(argv) == 4 and argv[:3] == ["git", "config", "--get"] and NAME_RE.match(argv[3]):
        return argv
    if len(argv) == 2 and argv[0] == "Test-Path":
        return argv
    if len(argv) == 2 and argv[0] == "port" and argv[1].isdigit() and 0 < int(argv[1]) < 65536:
        return argv
    raise VerifyRejected(f"verify command is not on the allowlist: {cmd}")


def run_verify(cmd: str, timeout: float = TIMEOUT_SECONDS) -> str:
    argv = parse_verify(cmd)
    if argv[0] == "Test-Path":
        return "True" if C.expand_path(argv[1]).exists() else "False"
    if argv[0] == "port":
        with socket.socket() as sock:
            sock.settimeout(1.0)
            return "open" if sock.connect_ex(("127.0.0.1", int(argv[1]))) == 0 else "closed"
    executable = shutil.which(argv[0])
    if not executable:
        raise VerifyFailed(f"command not found: {argv[0]}")
    full = [executable, *argv[1:]]
    if executable.lower().endswith((".cmd", ".bat")):
        full = ["cmd", "/c", *full]
    try:
        completed = subprocess.run(full, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise VerifyFailed(f"timed out after {timeout}s") from exc
    output = completed.stdout.strip() or completed.stderr.strip()
    if not output:
        raise VerifyFailed(f"no output (exit {completed.returncode})")
    return output.splitlines()[0].strip()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_safety.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/memlib/safety.py tests/test_safety.py
git commit -m "feat: secret scan and verify-command allowlist"
```

---

### Task 4: Gate — publish-time hard checks

**Files:**
- Create: `scripts/memlib/gate.py`
- Test: `tests/test_gate.py`

**Interfaces:**
- Consumes: `cards.*`, `store.list_cards/find_card/Layer`, `safety.scan_secrets/run_verify/VerifyRejected/VerifyFailed`
- Produces: `gate.GateResult(errors: list[str], warnings: list[str])` with `.ok`; `gate.AUTO_TYPES`; `gate.MAX_SENTENCES`; `gate.scope_overlaps(a, b) -> bool`; `gate.find_conflicts(card, layer) -> list[str]`; `gate.check(card, layer, auto=False) -> GateResult`

- [ ] **Step 1: Write the failing tests**

`tests/test_gate.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_gate.py -v`
Expected: FAIL with `ImportError: cannot import name 'gate'`.

- [ ] **Step 3: Implement gate**

`scripts/memlib/gate.py`:

```python
"""Publish-time hard checks shared by the manual and auto channels."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import cards as C
from . import safety, store

AUTO_TYPES = ("location", "fact")
MAX_SENTENCES = 5
PATH_LIKE_RE = re.compile(r"^(~[\\/]|[A-Za-z]:[\\/]|/)\S+$")
CODE_SPAN_RE = re.compile(r"`([^`]+)`")
WILDCARD_RE = re.compile(r"[*?\[]")


@dataclass
class GateResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _fixed_prefix(glob: str) -> str:
    match = WILDCARD_RE.search(glob)
    return glob[: match.start()] if match else glob


def scope_overlaps(a: str, b: str) -> bool:
    if a == b or "global" in (a, b) or "project" in (a, b):
        return True
    prefix_a, prefix_b = _fixed_prefix(a), _fixed_prefix(b)
    return prefix_a.startswith(prefix_b) or prefix_b.startswith(prefix_a)


def find_conflicts(card: C.Card, layer: store.Layer) -> list[str]:
    superseded = set(card.meta.get("supersedes") or [])
    return [
        other.id
        for other in store.list_cards(layer)
        if other.id != card.id
        and other.meta.get("status") == "published"
        and other.meta.get("subject") == card.meta["subject"]
        and scope_overlaps(str(other.meta.get("scope")), str(card.meta["scope"]))
        and other.id not in superseded
    ]


def _check_fact(meta: dict, errors: list[str]) -> None:
    try:
        output = safety.run_verify(str(meta["verify"]["cmd"]))
    except (safety.VerifyRejected, safety.VerifyFailed) as exc:
        errors.append(f"verify failed: {exc}")
        return
    if output != str(meta["value"]):
        errors.append(f"verify output {output!r} does not equal value {meta['value']!r}")
    elif not re.search(str(meta["verify"]["expect"]), output):
        errors.append(f"verify output {output!r} does not match expect {meta['verify']['expect']!r}")


def check(card: C.Card, layer: store.Layer, auto: bool = False) -> GateResult:
    result = GateResult(errors=C.validate_schema(card))
    if result.errors:
        return result
    meta, errors = card.meta, result.errors
    expected = C.layer_for_scope(str(meta["scope"]))
    if expected != layer.name:
        errors.append(f"scope {meta['scope']} belongs to the {expected} layer")
    for evidence in meta["evidence"]:
        if evidence.get("sha") != C.excerpt_sha(str(evidence["excerpt"])):
            errors.append(f"evidence sha mismatch: {evidence['source']}")
    secrets = safety.scan_secrets(C.dump(card))
    if secrets:
        errors.append("possible secret value in card: " + ", ".join(secrets))
    sentences = C.sentence_count(card.body)
    if sentences > MAX_SENTENCES:
        errors.append(f"body has {sentences} sentences; at most {MAX_SENTENCES} allowed")
    conflicts = find_conflicts(card, layer)
    if conflicts:
        errors.append("conflicts with published cards (declare supersedes): " + ", ".join(conflicts))
    for old in meta.get("supersedes") or []:
        if store.find_card(layer, old, "cards") is None:
            errors.append(f"supersedes unknown card: {old}")
    if meta["type"] == "location":
        if meta["kind"] == "secret" and layer.name != "personal":
            errors.append("secret locations may only live in the personal layer")
        if not C.expand_path(meta["path"]).exists():
            errors.append(f"path does not exist: {meta['path']}")
    if meta["type"] == "fact" and meta.get("verify"):
        _check_fact(meta, errors)
    if auto:
        if meta["type"] not in AUTO_TYPES:
            errors.append(f"type {meta['type']} cannot be auto-published")
        elif meta["type"] == "fact" and not meta.get("verify"):
            errors.append("auto-published facts need verify")
    if meta["type"] in ("procedure", "pitfall"):
        for span in CODE_SPAN_RE.findall(card.body):
            if PATH_LIKE_RE.match(span) and not C.expand_path(span).exists():
                result.warnings.append(f"referenced path not found: {span}")
    return result
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_gate.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/memlib/gate.py tests/test_gate.py
git commit -m "feat: publish gate with auto-channel rules"
```

---

### Task 5: Recall — search, ranking, usage log

**Files:**
- Create: `scripts/memlib/recall.py`
- Test: `tests/test_recall.py`

**Interfaces:**
- Consumes: `cards.*`, `store.layers/list_cards/personal_root/append_log/read_log/Layer`
- Produces: `recall.USAGE_LOG = "usage.jsonl"`, `recall.DEFAULT_LIMIT = 8`, `recall.Hit(card, layer, score)`, `recall.is_active(card, today) -> bool`, `recall.search(keywords, cwd, today, path=None, limit=8) -> list[Hit]`, `recall.format_line(card) -> str`, `recall.record_usage(hits)`, `recall.usage_counts(since: datetime) -> Counter`, `recall.hit_ids_since(since: datetime) -> set[str]`

- [ ] **Step 1: Write the failing tests**

`tests/test_recall.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_recall.py -v`
Expected: FAIL with `ImportError: cannot import name 'recall'`.

- [ ] **Step 3: Implement recall**

`scripts/memlib/recall.py`:

```python
"""Keyword and scope retrieval across layers, rendered as one compact line per card."""
from __future__ import annotations

import fnmatch
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from . import cards as C
from . import store

USAGE_LOG = "usage.jsonl"
DEFAULT_LIMIT = 8
SPECIFICITY = {"global": 0, "project": 1}


@dataclass
class Hit:
    card: C.Card
    layer: store.Layer
    score: int


def is_active(card: C.Card, today: date) -> bool:
    meta = card.meta
    if meta.get("status") != "published" or meta.get("confidence") == "low":
        return False
    review_after = C.as_date(meta.get("review_after"))
    return not (review_after and review_after + timedelta(days=C.OVERDUE_GRACE_DAYS) < today)


def _specificity(scope: str) -> int:
    return SPECIFICITY.get(scope, 2)


def _relative(path: str | None, layer: store.Layer) -> str | None:
    if path is None or layer.project_root is None:
        return None
    try:
        return Path(path).resolve().relative_to(layer.project_root.resolve()).as_posix()
    except ValueError:
        return None


def _scope_ok(scope: str, rel_path: str | None) -> bool:
    if scope in SPECIFICITY or rel_path is None:
        return True
    return fnmatch.fnmatch(rel_path, scope)


def _score(card: C.Card, keywords: list[str]) -> int:
    meta = card.meta
    triggers = [str(t).lower() for t in meta.get("triggers") or [] if t]
    subject = str(meta.get("subject", "")).lower()
    text = " ".join([card.body, str(meta.get("path") or ""), str(meta.get("value") or "")]).lower()
    score = 0
    for keyword in keywords:
        k = keyword.lower()
        if any(k in t or t in k for t in triggers):
            score += 2
        if k in subject:
            score += 2
        if k in text:
            score += 1
    return score


def _read_usage() -> list[dict]:
    return store.read_log(store.personal_root(), USAGE_LOG)


def usage_counts(since: datetime) -> Counter:
    counts: Counter = Counter()
    for entry in _read_usage():
        if datetime.fromisoformat(entry["ts"]) >= since:
            counts[entry["id"]] += 1
    return counts


def hit_ids_since(since: datetime) -> set[str]:
    return set(usage_counts(since))


def _last_hits() -> dict[str, str]:
    last: dict[str, str] = {}
    for entry in _read_usage():
        last[entry["id"]] = max(last.get(entry["id"], ""), entry["ts"])
    return last


def search(keywords: list[str], cwd: Path, today: date, path: str | None = None, limit: int = DEFAULT_LIMIT) -> list[Hit]:
    best: dict[str, tuple[tuple[int, int], Hit]] = {}
    for layer in store.layers(cwd):
        rel = _relative(path, layer)
        for card in store.list_cards(layer):
            if not is_active(card, today) or not _scope_ok(str(card.meta["scope"]), rel):
                continue
            score = _score(card, keywords)
            if score <= 0:
                continue
            rank = (1 if layer.name == "project" else 0, _specificity(str(card.meta["scope"])))
            subject = card.meta["subject"]
            if subject not in best or rank > best[subject][0]:
                best[subject] = (rank, Hit(card, layer, score))
    last = _last_hits()
    hits = [hit for _, hit in best.values()]
    hits.sort(key=lambda h: (h.score, _specificity(str(h.card.meta["scope"])), last.get(h.card.id, "")), reverse=True)
    return hits[:limit]


def record_usage(hits: list[Hit]) -> None:
    root = store.personal_root()
    for hit in hits:
        project = str(hit.layer.project_root) if hit.layer.project_root else None
        store.append_log(root, USAGE_LOG, {"id": hit.card.id, "layer": hit.layer.name, "project": project})


def format_line(card: C.Card) -> str:
    meta = card.meta
    if meta.get("type") == "location":
        return f"{meta['subject']} → {meta['path']}"
    if meta.get("type") == "fact" and meta.get("value") is not None:
        return f"[fact] {meta['subject']} = {meta['value']}"
    return f"[{meta.get('type')}] {C.first_sentence(card.body)}"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_recall.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/memlib/recall.py tests/test_recall.py
git commit -m "feat: layered recall with usage log"
```

---

### Task 6: Hot set and usage note

**Files:**
- Create: `scripts/memlib/hot.py`
- Test: `tests/test_hot.py`

**Interfaces:**
- Consumes: `recall.is_active/format_line/usage_counts`, `store.layers/list_cards`, `clock.now`
- Produces: `hot.HOT_BUDGET = 300`, `hot.USAGE_NOTE`, `hot.estimate_tokens(text) -> int`, `hot.memctl_path() -> Path`, `hot.build(cwd, today, budget=300) -> list[str]`, `hot.pinned_tokens(cwd, today) -> int`, `hot.render(cwd, today) -> str`

- [ ] **Step 1: Write the failing tests**

`tests/test_hot.py`:

```python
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


def test_render_mentions_memctl_and_candidates(env):
    personal = store.get_layer("personal", env.project)
    put_card(personal, sub="candidates")
    text = hot.render(env.project, TODAY)
    assert str(hot.memctl_path()) in text
    assert "1 张候选记忆" in text
    assert hot.estimate_tokens(hot.USAGE_NOTE) < 200
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_hot.py -v`
Expected: FAIL with `ImportError: cannot import name 'hot'`.

- [ ] **Step 3: Implement hot**

`scripts/memlib/hot.py`:

```python
"""Always-on context: the usage note plus a small hot set of cards."""
from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

from . import cards as C
from . import clock, recall, store

HOT_BUDGET = 300
HOT_WINDOW_DAYS = 30
USAGE_NOTE = (
    "[memory] 有一个长期记忆系统。遇到下列情况先检索再动手：要找文件、密钥或配置；"
    "要跑依赖环境的命令；在陌生项目里开始任务；准备问用户“X 在哪 / X 怎么做”。\n"
    "检索：python \"{memctl}\" recall <关键词…>（加 --full 看整张卡和证据）。\n"
    "记忆里的密钥只给路径，不要把值复制进代码、日志或聊天。"
)


def estimate_tokens(text: str) -> int:
    wide = sum(1 for ch in text if ord(ch) > 0x2E7F)
    return wide + math.ceil((len(text) - wide) / 4)


def memctl_path() -> Path:
    return Path(__file__).resolve().parent.parent / "memctl.py"


def _active_unique(cwd: Path, today: date) -> list[C.Card]:
    seen: set[str] = set()
    result = []
    for layer in store.layers(cwd):
        for card in store.list_cards(layer):
            subject = card.meta.get("subject")
            if recall.is_active(card, today) and subject not in seen:
                seen.add(subject)
                result.append(card)
    return result


def _cost(card: C.Card) -> int:
    return estimate_tokens(recall.format_line(card)) + 1


def build(cwd: Path, today: date, budget: int = HOT_BUDGET) -> list[str]:
    cards = _active_unique(cwd, today)
    counts = recall.usage_counts(clock.now() - timedelta(days=HOT_WINDOW_DAYS))
    pinned = [c for c in cards if c.meta.get("pinned")]
    frequent = sorted((c for c in cards if not c.meta.get("pinned") and counts[c.id]), key=lambda c: counts[c.id], reverse=True)
    lines, used = [], 0
    for card in pinned + frequent:
        cost = _cost(card)
        if used + cost > budget:
            continue
        lines.append(recall.format_line(card))
        used += cost
    return lines


def pinned_tokens(cwd: Path, today: date) -> int:
    return sum(_cost(c) for c in _active_unique(cwd, today) if c.meta.get("pinned"))


def render(cwd: Path, today: date) -> str:
    parts = [USAGE_NOTE.format(memctl=memctl_path())]
    lines = build(cwd, today)
    if lines:
        parts.append("常用记忆：\n" + "\n".join(f"- {line}" for line in lines))
    pending = sum(len(store.list_cards(layer, "candidates")) for layer in store.layers(cwd))
    if pending:
        parts.append(f"（有 {pending} 张候选记忆待确认，用户空闲时可提醒运行 /memory-system review）")
    return "\n".join(parts)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_hot.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/memlib/hot.py tests/test_hot.py
git commit -m "feat: hot set and usage note within token budget"
```

---

### Task 7: Lifecycle — state transitions

**Files:**
- Create: `scripts/memlib/lifecycle.py`
- Test: `tests/test_lifecycle.py`

**Interfaces:**
- Consumes: `cards.*`, `store.*`, `gate.check/GateResult`, `hot.pinned_tokens/HOT_BUDGET`
- Produces:
  - `lifecycle.LifecycleError`
  - `add_candidate(text, cwd, today) -> tuple[Layer, Card]`
  - `publish(card_id, cwd, today, auto=False) -> GateResult`
  - `reject(card_id, reason, cwd)`, `supersede(old_id, new_id, cwd, today) -> GateResult`, `retire(card_id, cwd)`
  - `set_pinned(card_id, cwd, today, on: bool)`, `renew(card_id, cwd, today)`, `demote(card_id, cwd) -> str`
  - `flag_review(card_ids, cwd, reason) -> list[str]`, `mark_stale(layer, card, reason)`
  - `publish` on a location first adds same-subject locations whose path is gone (or already `stale`) to `supersedes`; live same-subject locations still cause a conflict error, leaving the new card as a candidate (spec §8)

- [ ] **Step 1: Write the failing tests**

`tests/test_lifecycle.py`:

```python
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
    assert not lifecycle.publish("loc-new", env.project, TODAY, auto=True).ok
    old_path.unlink()
    assert lifecycle.publish("loc-new", env.project, TODAY, auto=True).ok
    assert store.find_card(personal(env), "loc-old", "archive").meta["superseded_by"] == "loc-new"


def test_reject_blocks_identical_readd(env):
    lifecycle.add_candidate(card_text(), env.project, TODAY)
    lifecycle.reject("pitfall-ps-utf8", "一次性问题", env.project)
    assert store.find_card(personal(env), "pitfall-ps-utf8", "candidates") is None
    with pytest.raises(lifecycle.LifecycleError, match="rejected before"):
        lifecycle.add_candidate(card_text(), env.project, TODAY)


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_lifecycle.py -v`
Expected: FAIL with `ImportError: cannot import name 'lifecycle'`.

- [ ] **Step 3: Implement lifecycle**

`scripts/memlib/lifecycle.py`:

```python
"""State transitions for cards. All writes to cards/, candidates/ and archive/ go through here."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from . import cards as C
from . import gate, hot, store


class LifecycleError(Exception):
    pass


def _body_sha(card: C.Card) -> str:
    return C.excerpt_sha(card.body.strip())


def _was_rejected(layer: store.Layer, card: C.Card) -> bool:
    sha = _body_sha(card)
    return any(
        e.get("action") == "reject" and e.get("subject") == card.meta["subject"] and e.get("body_sha") == sha
        for e in store.read_log(layer.root, "audit.jsonl")
    )


def _locate(card_id: str, cwd: Path, sub: str) -> tuple[store.Layer, C.Card]:
    for layer in store.layers(cwd):
        card = store.find_card(layer, card_id, sub)
        if card is not None:
            return layer, card
    raise LifecycleError(f"no {sub[:-1]} with id {card_id}")


def _review_after(card_type: str, today: date) -> date | None:
    days = C.REVIEW_DAYS.get(card_type)
    return today + timedelta(days=days) if days else None


def add_candidate(text: str, cwd: Path, today: date) -> tuple[store.Layer, C.Card]:
    card = C.parse(text)
    C.apply_defaults(card.meta, today)
    card.meta["status"] = "candidate"
    errors = C.validate_schema(card)
    if errors:
        raise LifecycleError("; ".join(errors))
    layer = store.get_layer(C.layer_for_scope(str(card.meta["scope"])), cwd)
    if store.id_exists(layer, card.id):
        raise LifecycleError(f"id already exists: {card.id}")
    if _was_rejected(layer, card):
        raise LifecycleError(f"identical content for {card.meta['subject']} was rejected before")
    store.write_card(layer, card, "candidates")
    store.audit(layer, "candidate", card.id, subject=card.meta["subject"])
    store.git_commit(layer, f"memctl: candidate {card.id}")
    return layer, card


def _adopt_dead_locations(layer: store.Layer, card: C.Card) -> None:
    """A new location replaces same-subject locations whose path is gone or already stale."""
    supersedes = list(card.meta.get("supersedes") or [])
    for other in store.list_cards(layer):
        if other.id == card.id or other.id in supersedes or other.meta.get("subject") != card.meta["subject"]:
            continue
        if other.meta.get("type") != "location" or other.meta.get("status") not in ("published", "stale"):
            continue
        path = other.meta.get("path")
        if other.meta.get("status") == "stale" or (path and not C.expand_path(path).exists()):
            supersedes.append(other.id)
    card.meta["supersedes"] = supersedes


def _archive(layer: store.Layer, card_id: str, status: str, **updates) -> None:
    card = store.find_card(layer, card_id, "cards")
    if card is None:
        raise LifecycleError(f"no card with id {card_id}")
    card.meta["status"] = status
    card.meta.update(updates)
    store.write_card(layer, card, "archive")
    store.remove_card(layer, card_id, "cards")
    store.audit(layer, status, card_id, **updates)


def publish(card_id: str, cwd: Path, today: date, auto: bool = False) -> gate.GateResult:
    layer, card = _locate(card_id, cwd, "candidates")
    if store.find_card(layer, card_id, "cards") is not None:
        raise LifecycleError(f"id already published: {card_id}")
    if card.meta.get("type") == "location":
        _adopt_dead_locations(layer, card)
    result = gate.check(card, layer, auto=auto)
    if not result.ok:
        return result
    meta = card.meta
    meta["status"] = "published"
    meta["publish_mode"] = "auto" if auto else "manual"
    meta["last_verified"] = today
    meta["review_after"] = _review_after(meta["type"], today)
    store.write_card(layer, card, "cards")
    store.remove_card(layer, card_id, "candidates")
    for old_id in meta.get("supersedes") or []:
        _archive(layer, old_id, "superseded", superseded_by=card_id)
    store.audit(layer, "publish", card_id, mode=meta["publish_mode"], subject=meta["subject"])
    store.git_commit(layer, f"memctl: publish {card_id}")
    return result


def reject(card_id: str, reason: str, cwd: Path) -> None:
    layer, card = _locate(card_id, cwd, "candidates")
    store.audit(layer, "reject", card_id, subject=card.meta["subject"], body_sha=_body_sha(card), reason=reason)
    store.remove_card(layer, card_id, "candidates")
    store.git_commit(layer, f"memctl: reject {card_id}")


def supersede(old_id: str, new_id: str, cwd: Path, today: date) -> gate.GateResult:
    layer, card = _locate(new_id, cwd, "candidates")
    if store.find_card(layer, old_id, "cards") is None:
        raise LifecycleError(f"{old_id} is not a published card in the {layer.name} layer")
    supersedes = list(card.meta.get("supersedes") or [])
    if old_id not in supersedes:
        supersedes.append(old_id)
    card.meta["supersedes"] = supersedes
    store.write_card(layer, card, "candidates")
    return publish(new_id, cwd, today)


def retire(card_id: str, cwd: Path) -> None:
    layer, _ = _locate(card_id, cwd, "cards")
    _archive(layer, card_id, "retired")
    store.git_commit(layer, f"memctl: retire {card_id}")


def set_pinned(card_id: str, cwd: Path, today: date, on: bool) -> None:
    layer, card = _locate(card_id, cwd, "cards")
    card.meta["pinned"] = on
    store.write_card(layer, card, "cards")
    if on and hot.pinned_tokens(cwd, today) > hot.HOT_BUDGET:
        card.meta["pinned"] = False
        store.write_card(layer, card, "cards")
        raise LifecycleError(f"pinned cards would exceed the {hot.HOT_BUDGET}-token hot budget; unpin one first")
    action = "pin" if on else "unpin"
    store.audit(layer, action, card_id)
    store.git_commit(layer, f"memctl: {action} {card_id}")


def renew(card_id: str, cwd: Path, today: date) -> None:
    layer, card = _locate(card_id, cwd, "cards")
    card.meta["last_verified"] = today
    card.meta["review_after"] = _review_after(card.meta["type"], today)
    card.meta["needs_review"] = False
    store.write_card(layer, card, "cards")
    store.audit(layer, "renew", card_id)
    store.git_commit(layer, f"memctl: renew {card_id}")


def demote(card_id: str, cwd: Path) -> str:
    layer, card = _locate(card_id, cwd, "cards")
    order = list(C.CONFIDENCES)
    current = card.meta.get("confidence", "medium")
    lowered = order[min(order.index(current) + 1, len(order) - 1)]
    card.meta["confidence"] = lowered
    card.meta["needs_review"] = False
    store.write_card(layer, card, "cards")
    store.audit(layer, "demote", card_id, confidence=lowered)
    store.git_commit(layer, f"memctl: demote {card_id}")
    return lowered


def flag_review(card_ids, cwd: Path, reason: str) -> list[str]:
    flagged = []
    for card_id in sorted(card_ids):
        try:
            layer, card = _locate(card_id, cwd, "cards")
        except LifecycleError:
            continue
        if card.meta.get("needs_review"):
            continue
        card.meta["needs_review"] = True
        store.write_card(layer, card, "cards")
        store.audit(layer, "flag", card_id, reason=reason)
        flagged.append(card_id)
    return flagged


def mark_stale(layer: store.Layer, card: C.Card, reason: str) -> None:
    card.meta["status"] = "stale"
    store.write_card(layer, card, "cards")
    store.audit(layer, "stale", card.id, reason=reason)
    store.git_commit(layer, f"memctl: stale {card.id}")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_lifecycle.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/memlib/lifecycle.py tests/test_lifecycle.py
git commit -m "feat: card lifecycle transitions"
```

---

### Task 8: Audit — report and deterministic expiry

**Files:**
- Create: `scripts/memlib/audit.py`
- Test: `tests/test_audit.py`

**Interfaces:**
- Consumes: `cards.*`, `store.*`, `gate.scope_overlaps`, `safety.run_verify`, `lifecycle.publish/mark_stale`, `recall.usage_counts`, `hot.render/estimate_tokens/HOT_BUDGET`
- Produces: `audit.UNUSED_DAYS = 90`, `audit.Report` (fields `stale, reverified, due, overdue, unused, needs_review, conflicts, auto_published, candidates: list[str]`, `hot_tokens: int`, method `render() -> str`), `audit.run(cwd, today) -> Report`, `audit.mark_reviewed()`, `audit.conflicts(layer) -> list[str]`

- [ ] **Step 1: Write the failing tests**

`tests/test_audit.py`:

```python
from datetime import date

from factory import card_text, put_card
from memlib import audit, lifecycle, store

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
    assert any("待审" in line for line in report.reverified)
    assert store.find_card(personal(env), "fact-flag", "cards").meta["status"] == "stale"
    assert store.find_card(personal(env), "fact-flag-v2", "candidates") is not None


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
```

Note: in `test_auto_published_listed_until_reviewed`, `mark_reviewed` and the publish can land in the same second; the filter is `ts > last_review`, so entries from the same second count as reviewed. That is the intended behavior.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_audit.py -v`
Expected: FAIL with `ImportError: cannot import name 'audit'`.

- [ ] **Step 3: Implement audit**

`scripts/memlib/audit.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_audit.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/memlib/audit.py tests/test_audit.py
git commit -m "feat: audit report with deterministic expiry"
```

---

### Task 9: Signals and inbox

**Files:**
- Create: `scripts/memlib/signals.py`, `scripts/memlib/inbox.py`
- Test: `tests/test_signals.py`, `tests/test_inbox.py`

**Interfaces:**
- Consumes: `store.personal_root/read_log/write_log`, `clock.now_iso`
- Produces:
  - `signals.Turn(line: int, role: str, text: str)`, `signals.Signals(hits: dict[str, list[int]], user_turns: int)` with `.should_distill` and `.summary()`
  - `signals.TRIGGERS`, `signals.MIN_TURNS_TO_QUEUE = 2`, `signals.is_memory_followup(turn) -> bool`
  - `signals.read_turns(path) -> list[Turn]`, `signals.detect(turns) -> Signals`
  - `inbox.INBOX = "inbox.jsonl"`, `inbox.RETENTION_DAYS = 30`, `inbox.entries()`, `inbox.add(transcript, conversation_id, signals)`, `inbox.done(transcript) -> bool`, `inbox.prune(today) -> int`

- [ ] **Step 1: Write the failing tests**

`tests/test_signals.py`:

```python
import pytest

from factory import write_transcript
from memlib import signals


def detect(tmp_path, turns):
    path = tmp_path / "t.jsonl"
    write_transcript(path, turns)
    return signals.detect(signals.read_turns(path))


def test_read_turns_extracts_user_query(tmp_path):
    path = tmp_path / "t.jsonl"
    write_transcript(path, [("user", "你好"), ("assistant", "在")])
    assert [(t.line, t.role, t.text) for t in signals.read_turns(path)] == [(1, "user", "你好"), (2, "assistant", "在")]


@pytest.mark.parametrize(
    "text, signal",
    [
        ("记住，以后都用 UTF8", "remember"),
        ("不对，不是这样", "correction"),
        (r"密钥放在 C:\keys\openai.env", "directed"),
    ],
)
def test_user_signals(tmp_path, text, signal):
    found = detect(tmp_path, [("user", text)])
    assert signal in found.hits and found.should_distill


def test_assistant_asking_location(tmp_path):
    found = detect(tmp_path, [("user", "帮我部署"), ("assistant", "配置文件放在哪？")])
    assert found.hits["asked_location"] == [2]


def test_memory_followup_is_ignored(tmp_path):
    found = detect(tmp_path, [("user", "[memory] 本轮对话里有可能值得记住的内容")])
    assert found.hits == {} and found.user_turns == 0


def test_plain_chat_has_no_trigger(tmp_path):
    found = detect(tmp_path, [("user", "帮我看下这段代码"), ("assistant", "好的")])
    assert not found.should_distill and found.user_turns == 1
    assert "user_turns=1" in found.summary()
```

`tests/test_inbox.py`:

```python
from datetime import date

from memlib import inbox, store


def test_add_dedupes_and_done(env):
    inbox.add("a.jsonl", "c1", "x")
    inbox.add("a.jsonl", "c1", "y")
    assert [e["signals"] for e in inbox.entries()] == ["y"]
    assert inbox.done("a.jsonl")
    assert inbox.entries() == []
    assert not inbox.done("a.jsonl")


def test_prune_old(env):
    store.write_log(store.personal_root(), inbox.INBOX, [
        {"ts": "2026-10-01T00:00:00", "transcript": "old"},
        {"ts": "2026-12-01T00:00:00", "transcript": "new"},
    ])
    assert inbox.prune(date(2026, 12, 4)) == 1
    assert [e["transcript"] for e in inbox.entries()] == ["new"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_signals.py tests/test_inbox.py -v`
Expected: FAIL with `ImportError: cannot import name 'signals'` / `'inbox'`.

- [ ] **Step 3: Implement signals and inbox**

`scripts/memlib/signals.py`:

```python
"""Transcript parsing and memory-signal detection for the stop hook."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

REMEMBER_RE = re.compile(r"记住|记一下|以后都|以后(请|要|别)|别再|下次|(?i:\bremember\b|\bfrom now on\b)")
CORRECTION_RE = re.compile(r"不对|不是这样|错了|搞错|不是这个|(?i:\bthat'?s wrong\b|\bnot what i\b)")
PATH_RE = re.compile(r"(?:[A-Za-z]:\\|~[\\/]|\\\\|/(?:etc|home|usr|opt|var|Users)/)\S+")
DIRECT_RE = re.compile(r"找|在|放|存|路径|位置|目录|(?i:\bwhere\b|\bpath\b|\blocated\b)")
ASK_LOCATION_RE = re.compile(r"在哪|哪个(路径|目录|文件夹|位置)|路径是什么|(?i:where (is|are|can i find|do you keep))")
QUERY_RE = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.S)
FOLLOWUP_MARK = "[memory]"
TRIGGERS = ("remember", "correction", "directed", "asked_location")
MIN_TURNS_TO_QUEUE = 2


@dataclass
class Turn:
    line: int
    role: str
    text: str


@dataclass
class Signals:
    hits: dict[str, list[int]]
    user_turns: int

    @property
    def should_distill(self) -> bool:
        return any(self.hits.get(name) for name in TRIGGERS)

    def summary(self) -> str:
        parts = [f"{name}@" + ",".join(f"L{n}" for n in lines) for name, lines in self.hits.items()]
        parts.append(f"user_turns={self.user_turns}")
        return "; ".join(parts)


def is_memory_followup(turn: Turn) -> bool:
    return turn.role == "user" and FOLLOWUP_MARK in turn.text[:300]


def read_turns(path: Path) -> list[Turn]:
    turns = []
    with Path(path).open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            role = record.get("role")
            if role not in ("user", "assistant"):
                continue
            content = (record.get("message") or {}).get("content") or []
            text = "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
            if role == "user":
                match = QUERY_RE.search(text)
                text = match.group(1) if match else text
            if text.strip():
                turns.append(Turn(number, role, text))
    return turns


def detect(turns: list[Turn]) -> Signals:
    hits: dict[str, list[int]] = {name: [] for name in TRIGGERS}
    user_turns = 0
    for turn in turns:
        if is_memory_followup(turn):
            continue
        if turn.role == "user":
            user_turns += 1
            if REMEMBER_RE.search(turn.text):
                hits["remember"].append(turn.line)
            if CORRECTION_RE.search(turn.text):
                hits["correction"].append(turn.line)
            if PATH_RE.search(turn.text) and DIRECT_RE.search(turn.text):
                hits["directed"].append(turn.line)
        elif ASK_LOCATION_RE.search(turn.text):
            hits["asked_location"].append(turn.line)
    return Signals({name: lines for name, lines in hits.items() if lines}, user_turns)
```

`scripts/memlib/inbox.py`:

```python
"""Queue of transcripts awaiting batch distillation (personal layer only)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import clock, store

INBOX = "inbox.jsonl"
RETENTION_DAYS = 30


def entries() -> list[dict]:
    return store.read_log(store.personal_root(), INBOX)


def add(transcript: str, conversation_id: str, signals: str) -> None:
    kept = [e for e in entries() if e.get("transcript") != transcript]
    kept.append({"ts": clock.now_iso(), "transcript": transcript, "conversation_id": conversation_id, "signals": signals})
    store.write_log(store.personal_root(), INBOX, kept)


def done(transcript: str) -> bool:
    current = entries()
    kept = [e for e in current if e.get("transcript") != transcript]
    store.write_log(store.personal_root(), INBOX, kept)
    return len(kept) != len(current)


def prune(today: date) -> int:
    cutoff = datetime.combine(today - timedelta(days=RETENTION_DAYS), datetime.min.time())
    current = entries()
    kept = [e for e in current if datetime.fromisoformat(e["ts"]) >= cutoff]
    if len(kept) != len(current):
        store.write_log(store.personal_root(), INBOX, kept)
    return len(current) - len(kept)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_signals.py tests/test_inbox.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/memlib/signals.py scripts/memlib/inbox.py tests/test_signals.py tests/test_inbox.py
git commit -m "feat: transcript signals and inbox queue"
```

---

### Task 10: CLI and end-to-end flow

**Files:**
- Create: `scripts/memlib/cli.py`, `scripts/memctl.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: everything above
- Produces: `cli.main(argv=None) -> int`; commands `init [--project]`, `recall <kw…> [--full] [--limit N] [--path P]`, `candidate add <file>`, `publish [--auto] <id>`, `reject <id> --reason R`, `supersede <old> <new>`, `retire <id>`, `renew <id>`, `demote <id>`, `pin <id>`, `unpin <id>`, `hot`, `audit [--mark-reviewed]`, `inbox list|done <transcript>|prune`, `lint`. Exit 0 on success, 1 on error or gate failure, 2 on usage error.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli.py`:

```python
from factory import card_text
from memlib import cli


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


def test_hot_and_lint(env, capsys):
    code, out, _ = run(capsys, "hot")
    assert code == 0 and "[memory]" in out and "tokens" in out
    assert run(capsys, "lint")[0] == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_cli.py -v`
Expected: FAIL with `ImportError: cannot import name 'cli'`.

- [ ] **Step 3: Implement cli and entry script**

`scripts/memlib/cli.py`:

```python
"""memctl command-line interface."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import audit, clock, gate, hot, inbox, lifecycle, recall, store
from . import cards as C


def _report_gate(result: gate.GateResult) -> int:
    for warning in result.warnings:
        print(f"warning: {warning}")
    if result.ok:
        print("published")
        return 0
    for error in result.errors:
        print(f"error: {error}", file=sys.stderr)
    return 1


def cmd_init(args, cwd, today):
    root = cwd / ".cursor" / "memory" if args.project else store.personal_root()
    store.init_layer(root, git=not args.project)
    print(f"memory layer ready: {root}")
    return 0


def cmd_recall(args, cwd, today):
    hits = recall.search(args.keywords, cwd, today, path=args.path, limit=args.limit)
    if not hits:
        print("（没有匹配的记忆）")
        return 0
    recall.record_usage(hits)
    for hit in hits:
        if args.full:
            print(f"# {hit.layer.name}:{hit.card.id}\n{C.dump(hit.card)}")
        else:
            print(recall.format_line(hit.card))
    return 0


def cmd_candidate(args, cwd, today):
    layer, card = lifecycle.add_candidate(Path(args.file).read_text(encoding="utf-8"), cwd, today)
    print(f"candidate {card.id} → {layer.name} layer")
    return 0


def cmd_publish(args, cwd, today):
    return _report_gate(lifecycle.publish(args.id, cwd, today, auto=args.auto))


def cmd_reject(args, cwd, today):
    lifecycle.reject(args.id, args.reason, cwd)
    print(f"rejected {args.id}")
    return 0


def cmd_supersede(args, cwd, today):
    return _report_gate(lifecycle.supersede(args.old, args.new, cwd, today))


def cmd_retire(args, cwd, today):
    lifecycle.retire(args.id, cwd)
    print(f"retired {args.id}")
    return 0


def cmd_renew(args, cwd, today):
    lifecycle.renew(args.id, cwd, today)
    print(f"renewed {args.id}")
    return 0


def cmd_demote(args, cwd, today):
    print(f"{args.id} confidence → {lifecycle.demote(args.id, cwd)}")
    return 0


def cmd_pin(args, cwd, today):
    lifecycle.set_pinned(args.id, cwd, today, on=args.cmd == "pin")
    print(f"{args.cmd} {args.id}")
    return 0


def cmd_hot(args, cwd, today):
    text = hot.render(cwd, today)
    print(text)
    print(f"\n（约 {hot.estimate_tokens(text)} tokens）")
    return 0


def cmd_audit(args, cwd, today):
    if args.mark_reviewed:
        audit.mark_reviewed()
        print("review marked")
        return 0
    print(audit.run(cwd, today).render())
    return 0


def cmd_inbox(args, cwd, today):
    if args.action == "list":
        items = inbox.entries()
        if not items:
            print("（队列为空）")
        for entry in items:
            print(f"{entry['ts']}  {entry['transcript']}  [{entry.get('signals', '')}]")
        return 0
    if args.action == "done":
        if not args.transcript:
            print("error: inbox done needs a transcript path", file=sys.stderr)
            return 2
        print("removed" if inbox.done(args.transcript) else "not queued")
        return 0
    print(f"pruned {inbox.prune(today)}")
    return 0


def cmd_lint(args, cwd, today):
    problems = []
    for layer in store.layers(cwd):
        for sub in ("cards", "candidates"):
            broken: list[str] = []
            for card in store.list_cards(layer, sub, errors=broken):
                problems.extend(f"{layer.name}:{sub}/{card.id}: {e}" for e in C.validate_schema(card))
            problems.extend(f"{layer.name}:{sub}: {e}" for e in broken)
        problems.extend(f"conflict {c}" for c in audit.conflicts(layer))
    for problem in problems:
        print(problem)
    print("ok" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="memctl", description="Layered long-term memory for Cursor agents.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init")
    p.add_argument("--project", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("recall")
    p.add_argument("keywords", nargs="+")
    p.add_argument("--full", action="store_true")
    p.add_argument("--limit", type=int, default=recall.DEFAULT_LIMIT)
    p.add_argument("--path")
    p.set_defaults(func=cmd_recall)

    p = sub.add_parser("candidate")
    p.add_argument("action", choices=["add"])
    p.add_argument("file")
    p.set_defaults(func=cmd_candidate)

    p = sub.add_parser("publish")
    p.add_argument("id")
    p.add_argument("--auto", action="store_true")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("reject")
    p.add_argument("id")
    p.add_argument("--reason", required=True)
    p.set_defaults(func=cmd_reject)

    p = sub.add_parser("supersede")
    p.add_argument("old")
    p.add_argument("new")
    p.set_defaults(func=cmd_supersede)

    for name, func in (("retire", cmd_retire), ("renew", cmd_renew), ("demote", cmd_demote), ("pin", cmd_pin), ("unpin", cmd_pin)):
        p = sub.add_parser(name)
        p.add_argument("id")
        p.set_defaults(func=func)

    sub.add_parser("hot").set_defaults(func=cmd_hot)

    p = sub.add_parser("audit")
    p.add_argument("--mark-reviewed", action="store_true")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("inbox")
    p.add_argument("action", choices=["list", "done", "prune"])
    p.add_argument("transcript", nargs="?")
    p.set_defaults(func=cmd_inbox)

    sub.add_parser("lint").set_defaults(func=cmd_lint)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, Path.cwd(), clock.today())
    except (lifecycle.LifecycleError, store.StoreError, C.CardError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
```

`scripts/memctl.py`:

```python
#!/usr/bin/env python3
"""memctl entry point; see `python memctl.py --help`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from memlib.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run all tests**

Run: `python -m pytest -v`
Expected: all PASS.

- [ ] **Step 5: Smoke-test the entry script**

Run: `python scripts/memctl.py --help`
Expected: usage text listing `init, recall, candidate, publish, reject, supersede, retire, renew, demote, pin, unpin, hot, audit, inbox, lint`.

- [ ] **Step 6: Commit**

```bash
git add scripts/memlib/cli.py scripts/memctl.py tests/test_cli.py
git commit -m "feat: memctl CLI"
```

---

### Task 11: Hooks — sessionStart and stop

**Files:**
- Create: `scripts/hooks/session_start_hook.py`, `scripts/hooks/stop_hook.py`
- Test: `tests/test_hooks.py`

**Interfaces:**
- Consumes: `hot.render`, `inbox.add/prune`, `signals.read_turns/detect/MIN_TURNS_TO_QUEUE`, `recall.hit_ids_since`, `lifecycle.flag_review`, `store.personal_root/append_log`, `clock.today`
- Produces: `session_start_hook.handle(payload) -> dict` returning `{"additional_context": str}`; `stop_hook.handle(payload) -> dict` returning `{}` or `{"followup_message": str}`; both scripts' `main()` print ASCII-only JSON and never raise. State file `hook-state.json` in the personal root: `{conversation_id: {"last_line": int, "pending": bool}}`.

- [ ] **Step 1: Write the failing tests**

`tests/test_hooks.py`:

```python
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from factory import put_card, write_transcript
from memlib import inbox, recall, store

HOOKS = Path(__file__).resolve().parents[1] / "scripts" / "hooks"


def load_hook(name):
    spec = importlib.util.spec_from_file_location(name, HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def payload(transcript, env, conversation="c1"):
    return {"status": "completed", "loop_count": 0, "transcript_path": str(transcript),
            "conversation_id": conversation, "workspace_roots": [str(env.project)]}


def test_signal_triggers_one_followup_then_queues(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    turns = [("user", "密钥放在 C:\\keys\\openai.env，记住"), ("assistant", "好的")]
    write_transcript(transcript, turns)
    out = hook.handle(payload(transcript, env))
    assert out["followup_message"].startswith("[memory]")

    turns += [("user", out["followup_message"]), ("assistant", "无需记忆")]
    write_transcript(transcript, turns)
    assert hook.handle(payload(transcript, env)) == {}

    turns += [("user", "继续"), ("assistant", "好")]
    write_transcript(transcript, turns)
    assert hook.handle(payload(transcript, env)) == {}
    assert [e["transcript"] for e in inbox.entries()] == [str(transcript)]


def test_short_plain_session_not_queued(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "你好"), ("assistant", "你好")])
    assert hook.handle(payload(transcript, env)) == {}
    assert inbox.entries() == []


def test_non_completed_status_ignored(env):
    hook = load_hook("stop_hook")
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "记住这个")])
    assert hook.handle({**payload(transcript, env), "status": "aborted"}) == {}


def test_correction_flags_cards_hit_in_conversation(env):
    hook = load_hook("stop_hook")
    personal = store.get_layer("personal", env.project)
    transcript = env.tmp / "t.jsonl"
    turns = [("user", "PowerShell 乱码怎么办"), ("assistant", "先设 UTF8")]
    write_transcript(transcript, turns)
    card = put_card(personal)
    recall.record_usage([recall.Hit(card, personal, 1)])
    write_transcript(transcript, turns + [("user", "不对，还是乱码"), ("assistant", "抱歉")])
    out = hook.handle(payload(transcript, env))
    assert "followup_message" in out
    assert store.find_card(personal, card.id, "cards").meta["needs_review"] is True


def test_stop_main_is_ascii_and_never_raises(env):
    script = HOOKS / "stop_hook.py"
    broken = subprocess.run([sys.executable, str(script)], input=b"not json", capture_output=True)
    assert broken.returncode == 0 and broken.stdout == b"{}"
    transcript = env.tmp / "t.jsonl"
    write_transcript(transcript, [("user", "记住：日志在 C:\\logs 下面")])
    real = subprocess.run([sys.executable, str(script)], input=json.dumps(payload(transcript, env)).encode(), capture_output=True)
    text = real.stdout.decode("ascii")
    assert json.loads(text)["followup_message"].startswith("[memory]")


def test_session_start_injects_note_and_pinned(env):
    personal = store.get_layer("personal", env.project)
    put_card(personal, pinned=True)
    out = load_hook("session_start_hook").handle({"workspace_roots": [str(env.project)]})
    assert "memctl.py" in out["additional_context"]
    assert "[pitfall]" in out["additional_context"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_hooks.py -v`
Expected: FAIL with `FileNotFoundError` for `scripts/hooks/stop_hook.py`.

- [ ] **Step 3: Implement the hooks**

`scripts/hooks/session_start_hook.py`:

```python
#!/usr/bin/env python3
"""Cursor sessionStart hook: inject the memory usage note and hot set."""
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from memlib import clock, hot, inbox, store  # noqa: E402


def handle(payload: dict) -> dict:
    roots = payload.get("workspace_roots") or []
    cwd = Path(roots[0]) if roots else Path.home()
    today = clock.today()
    inbox.prune(today)
    return {"additional_context": hot.render(cwd, today)}


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        out = handle(json.loads(raw or "{}"))
    except Exception:  # a broken hook must never block the agent
        try:
            store.append_log(store.personal_root(), "hook-errors.jsonl", {"hook": "sessionStart", "error": traceback.format_exc()})
        except Exception:
            pass
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))


if __name__ == "__main__":
    main()
```

`scripts/hooks/stop_hook.py`:

```python
#!/usr/bin/env python3
"""Cursor stop hook: distill memory on strong signals, otherwise queue the transcript."""
import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from memlib import inbox, lifecycle, recall, signals, store  # noqa: E402

STATE_FILE = "hook-state.json"
SKILL_PATH = Path(__file__).resolve().parents[2] / "SKILL.md"
FOLLOWUP = (
    "[memory] 本轮对话里有可能值得长期记住的内容（信号：{summary}；聊天记录：{transcript}）。"
    "请读取 {skill}，按其中“即时提炼”一节处理：只写候选卡；符合自动通道的指路卡、事实卡用 publish --auto 发布；"
    "其余候选卡留给用户审核。如果都不值得记，只回复“无需记忆”。"
)


def _load_state(root: Path) -> dict:
    path = root / STATE_FILE
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save_state(root: Path, state: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / STATE_FILE).write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def handle(payload: dict) -> dict:
    if payload.get("status") != "completed":
        return {}
    transcript = payload.get("transcript_path")
    if not transcript or not Path(transcript).is_file():
        return {}
    conversation = payload.get("conversation_id") or transcript
    roots = payload.get("workspace_roots") or []
    cwd = Path(roots[0]) if roots else Path.home()
    root = store.personal_root()
    state = _load_state(root)
    entry = state.get(conversation, {"last_line": 0, "pending": False})
    turns = signals.read_turns(Path(transcript))
    fresh = [t for t in turns if t.line > entry["last_line"]]
    entry["last_line"] = max((t.line for t in turns), default=entry["last_line"])
    response: dict = {}
    if entry.get("pending"):
        entry["pending"] = False
    else:
        found = signals.detect(fresh)
        if found.hits.get("correction"):
            started = datetime.fromtimestamp(Path(transcript).stat().st_ctime).replace(microsecond=0)
            lifecycle.flag_review(recall.hit_ids_since(started), cwd, f"user correction in {conversation}")
        if found.should_distill:
            entry["pending"] = True
            response = {"followup_message": FOLLOWUP.format(summary=found.summary(), transcript=transcript, skill=SKILL_PATH)}
        else:
            overall = signals.detect(turns)
            if overall.user_turns >= signals.MIN_TURNS_TO_QUEUE:
                inbox.add(transcript, conversation, overall.summary())
    state[conversation] = entry
    _save_state(root, state)
    return response


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        out = handle(json.loads(raw or "{}"))
    except Exception:  # a broken hook must never block the agent
        try:
            store.append_log(store.personal_root(), "hook-errors.jsonl", {"hook": "stop", "error": traceback.format_exc()})
        except Exception:
            pass
        out = {}
    sys.stdout.write(json.dumps(out, ensure_ascii=True))


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run all tests**

Run: `python -m pytest -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/hooks tests/test_hooks.py
git commit -m "feat: sessionStart and stop hooks"
```

---

### Task 12: Skill, installation and live verification

**Files:**
- Create: `SKILL.md`
- Create (outside repo): `C:/Users/liaodingsen.CES/.cursor/hooks.json` (does not exist yet; verified)
- Create (outside repo): personal layer `C:/Users/liaodingsen.CES/.cursor/memory/` via `memctl init`

**Interfaces:**
- Consumes: the `memctl` command set from Task 10; the `[memory]` follow-up text from Task 11 (it names `SKILL.md` and the section "即时提炼").

- [ ] **Step 1: Write SKILL.md**

`SKILL.md`:

````markdown
---
name: memory-system
description: 维护分层长期记忆：从聊天记录提炼经验卡、校验发布、审核、审计和退役。Use when a message starts with "[memory]", when the user runs /memory-system review or /memory-system audit, or asks to remember, review, audit or retire memories (记住、记忆审核、记忆审计、退役记忆).
---

# 记忆系统维护

日常检索不需要本 skill：按会话开始时注入的 `[memory]` 说明运行 `recall` 即可。本 skill 只用于写入和维护。

## 命令

先定义（PowerShell）：

```powershell
$M = "$env:USERPROFILE\.cursor\skills\memory-system\scripts\memctl.py"
```

| 命令 | 用途 |
|---|---|
| `python $M recall <关键词…> [--full]` | 检索 |
| `python $M candidate add <文件>` | 写入候选卡 |
| `python $M publish [--auto] <id>` | 发布（`--auto` 只用于指路卡和带 verify 的事实卡） |
| `python $M reject <id> --reason "<原因>"` | 拒绝候选卡 |
| `python $M supersede <旧id> <新候选id>` | 用新卡替代旧卡 |
| `python $M retire <id>` / `renew <id>` / `demote <id>` | 退役 / 续期 / 降置信度 |
| `python $M pin <id>` / `unpin <id>` | 置顶进热门区 |
| `python $M audit [--mark-reviewed]` | 审计报告 / 记录一次审核完成 |
| `python $M inbox list` / `inbox done <记录路径>` | 待提炼队列 |
| `python $M init --project` | 在当前项目根目录启用项目层 |

## 硬规则

- 只能通过 memctl 修改记忆，不要直接编辑 `cards/`、`archive/` 或任何日志。
- 证据摘录必须逐字复制自聊天记录或命令输出，`source` 写成 `transcript:<记录文件名>#L<行号>`。
- 永远不写密钥、token、密码的值。指路卡只写路径。
- 正文 1–5 句，写成"在 X 情况下做 Y，因为 Z"。事实卡正文不要重复 `value`。
- `scope: global` 进个人层；`project` 或路径通配（如 `src/api/**`）进项目层。密钥类指路卡只能是 `global`。

## 写入门控

至少满足一条才写：
1. 用户明确说要记住（记住 / 以后都 / 别再 / 下次）。
2. 同一问题在两次以上会话出现。
3. 用户纠正了 agent，且这个纠正以后还会用到。
4. 明确拍板的决策及理由。
5. 指路或事实，且符合下面的自动通道条件。

任一条成立就不写：
1. 只对这次任务有用。
2. 看代码、文档或 `--help` 就能直接得到。
3. 未经用户确认、也未被验证的推测。
4. 含密钥、token、密码或个人隐私的值。
5. 拿不出证据摘录。

指路卡：用户指过的路径，或高价值类别（凭据、配置、日志目录、数据集、文档入口、外部工具安装位置）→ 写；普通源码、临时文件、一次性下载、本次任务产物 → 不写。

## 卡片模板

通用（preference / procedure / pitfall / decision）：

```markdown
---
id: pitfall-powershell-utf8
type: pitfall
scope: global
subject: powershell.output-encoding
triggers: [powershell, 乱码, utf8]
confidence: high
evidence:
  - source: transcript:<uuid>.jsonl#L12
    excerpt: "<逐字摘录>"
---
在 PowerShell 中运行会输出中文的命令前，先设置 UTF8 输出编码，因为默认代码页会导致乱码。
```

指路卡（location）额外字段：`path`、`kind`（secret / config / log / data / docs / tool）、`origin`（user-directed / agent-found）。

事实卡（fact）额外字段：

```yaml
value: "v20.19.5"
verify:
  cmd: "node --version"   # 只允许：<工具> --version|version、where/which <名字>、git config --get <键>、Test-Path <路径>、port <端口>
  expect: "^v20\\."
```

事实卡的 `value` 必须是先实际运行 `verify.cmd` 得到的第一行输出。

## 流程一：即时提炼（消息以 `[memory]` 开头）

1. 读取消息给出的聊天记录文件中信号对应的行（每行一个 JSON；用户发言在 `<user_query>` 中）。
2. 逐条按"写入门控"判断；不值得记的直接跳过。
3. 每张卡写到临时文件 `$env:TEMP\memory-<id>.md`，运行 `candidate add`。
4. 指路卡、带 verify 的事实卡：运行 `publish --auto <id>`；失败则保留为候选，并记下失败原因。
5. 其他类型保持候选，不要发布。
6. 用 1–3 句话告诉用户：自动发布了哪些、留了哪些候选。都不值得记时只回复"无需记忆"。

这一轮不要做与记忆无关的事。

## 流程二：批量审核（/memory-system review）

1. 运行 `audit`。先列出"自上次审核以来自动发布"的卡，问用户是否撤销（撤销 = `retire`）。
2. 运行 `inbox list`，逐个读取记录，按流程一第 2–3 步产出候选卡；每条处理完运行 `inbox done <路径>`。
3. 对每张候选卡展示：一句话摘要、证据摘录、冲突提示。用 AskQuestion 让用户选：发布 / 修改后发布 / 拒绝。有冲突时用 `supersede`，拒绝时用 `reject --reason`。
4. 对"待复核""已到复核期"的卡，问用户：仍然正确（`renew`）/ 需要修改（写新卡后 `supersede`）/ 不再可靠（`demote`）/ 退役（`retire`）。
5. 全部处理完后运行 `audit --mark-reviewed`。

## 流程三：审计（/memory-system audit）

运行 `audit`，向用户转述报告。脚本已自动处理的失效（路径不存在、验证命令不可用）只需告知；其余每一项都先问用户再处理。

## 派发子 agent

如果子 agent 没有收到 `[memory]` 说明，在派发的任务说明里加一行：
"需要找文件、密钥、配置或环境信息时，先运行 `python "<memctl.py 完整路径>" recall <关键词>`。"
````

- [ ] **Step 2: Initialize the personal layer**

Run: `python scripts/memctl.py init`
Expected: `memory layer ready: C:\Users\liaodingsen.CES\.cursor\memory`, and `C:\Users\liaodingsen.CES\.cursor\memory\.git` exists.

- [ ] **Step 3: Install the user-level hooks**

Create `C:/Users/liaodingsen.CES/.cursor/hooks.json` (confirm it still does not exist first; if it does, merge these two entries into it instead of overwriting):

```json
{
  "version": 1,
  "hooks": {
    "sessionStart": [
      { "command": "python ./skills/memory-system/scripts/hooks/session_start_hook.py", "timeout": 10 }
    ],
    "stop": [
      { "command": "python ./skills/memory-system/scripts/hooks/stop_hook.py", "timeout": 15, "loop_limit": 10 }
    ]
  }
}
```

- [ ] **Step 4: Smoke-test hooks from the shell**

Run (PowerShell):

```powershell
'{"workspace_roots":["E:\\debug"]}' | python scripts/hooks/session_start_hook.py
```

Expected: one line of ASCII JSON with an `additional_context` key containing `\u` escapes.

Run: `python scripts/memctl.py hot`
Expected: the Chinese usage note is readable (not mojibake) and the trailing token estimate is below 450.

- [ ] **Step 5: Live checks in Cursor (record results in the spec §13)**

1. Open Cursor Settings → Hooks (or the Hooks output channel); confirm both hooks are loaded without errors.
2. Start a new Agent chat and ask: "你的上下文里有以 [memory] 开头的说明吗？原样复述第一行。" Expected: the agent quotes the usage note.
3. In that chat, have the agent dispatch a subagent with the prompt "你的上下文里有以 [memory] 开头的说明吗？只回答有或没有。" Record the answer as spec item 5. If "没有", the SKILL.md "派发子 agent" section is the fallback (already written).
4. In a chat, say "记住：测试用的日志目录在 E:\debug\bin". Expected: after the reply, a `[memory]` follow-up turn runs automatically, and `python scripts/memctl.py recall 日志` returns a line with `E:\debug\bin`.
5. Open that chat's transcript jsonl and check how the follow-up turn is stored; confirm `[memory]` appears within its first 300 characters (spec item 6). If it does not, adjust `signals.is_memory_followup` accordingly and add a test with the observed shape.
6. Ask an agent to run `python "$env:USERPROFILE\.cursor\skills\memory-system\scripts\memctl.py" recall 日志` and confirm the Chinese output is readable in the agent's shell capture.
7. Check `C:\Users\liaodingsen.CES\.cursor\memory\hook-errors.jsonl` does not exist (or is empty).

- [ ] **Step 6: Commit**

```bash
git add SKILL.md docs/specs/2026-12-04-memory-system-design.md
git commit -m "feat: memory-system skill and install notes"
```

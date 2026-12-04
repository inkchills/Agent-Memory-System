"""Memory layers on disk: discovery, card files, jsonl logs and git."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import cards as C
from . import clock

SUBDIRS = ("cards", "candidates", "archive")
GIT_IGNORED = ("usage.jsonl", "inbox.jsonl", "hook-state.json", "hook-state.json.tmp", "hook-state.json.*.tmp",
               "hook-errors.jsonl", "events.jsonl", "eval-baseline.json")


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
    if not git:
        return
    _update_gitignore(root / ".gitignore")
    if (root / ".git").exists():
        _untrack_ignored(root)
        return
    try:
        subprocess.run(["git", "init", "-q", str(root)], check=False)
    except FileNotFoundError:
        print(f"warning: git not found; {root} is not versioned", file=sys.stderr)


def _update_gitignore(path: Path) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    present = {line.strip() for line in text.splitlines()}
    missing = [name for name in GIT_IGNORED if name not in present]
    if not missing:
        return
    if text and not text.endswith("\n"):
        text += "\n"
    path.write_text(text + "".join(f"{name}\n" for name in missing), encoding="utf-8")


def _untrack_ignored(root: Path) -> None:
    """Layers created before a name joined GIT_IGNORED may still track it; `git add -A` would keep committing it."""
    for name in GIT_IGNORED:
        try:
            result = subprocess.run(
                ["git", "-C", str(root), "rm", "-r", "--cached", "--ignore-unmatch", "-q", name],
                capture_output=True, check=False, text=True, encoding="utf-8", errors="replace",
            )
        except FileNotFoundError:
            print(f"warning: git not found; {root} is not versioned", file=sys.stderr)
            return
        if result.returncode != 0:
            output = ((result.stdout or "") + (result.stderr or "")).strip()
            first = output.splitlines()[0] if output else ""
            print(f"warning: git rm --cached failed in {root}: {first}", file=sys.stderr)
            return


def list_cards(layer: Layer, sub: str = "cards", errors: list[str] | None = None) -> list[C.Card]:
    directory = layer.dir(sub)
    if not directory.is_dir():
        return []
    result = []
    for path in sorted(directory.glob("*.md")):
        try:
            card = C.load(path)
        except (C.CardError, yaml.YAMLError, UnicodeDecodeError) as exc:
            if errors is not None:
                errors.append(f"{path.name}: {exc}")
            continue
        problems = C.validate_schema(card)
        if problems:
            if errors is not None:
                errors.append(f"{path.name}: {problems[0]}")
            continue
        result.append(card)
    return result


def _card_path(layer: Layer, sub: str, card_id: str) -> Path:
    if not isinstance(card_id, str) or not C.ID_RE.fullmatch(card_id):
        raise StoreError(f"invalid card id: {card_id!r}")
    return layer.dir(sub) / f"{card_id}.md"


def find_card(layer: Layer, card_id: str, sub: str) -> C.Card | None:
    path = _card_path(layer, sub, card_id)
    return C.load(path) if path.exists() else None


def write_card(layer: Layer, card: C.Card, sub: str) -> Path:
    path = _card_path(layer, sub, card.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(C.dump(card), encoding="utf-8")
    card.path = path
    return path


def remove_card(layer: Layer, card_id: str, sub: str) -> None:
    _card_path(layer, sub, card_id).unlink(missing_ok=True)


def id_exists(layer: Layer, card_id: str) -> bool:
    return any(_card_path(layer, sub, card_id).exists() for sub in SUBDIRS)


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
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict):
                entries.append(entry)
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
    try:
        subprocess.run(["git", "-C", str(layer.root), "add", "-A"], capture_output=True, check=False)
        result = subprocess.run(
            ["git", "-C", str(layer.root), "commit", "-q", "-m", message],
            capture_output=True, check=False, text=True, encoding="utf-8", errors="replace",
        )
    except FileNotFoundError:
        print(f"warning: git not found; {layer.root} is not versioned", file=sys.stderr)
        return
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0 and "nothing to commit" not in output:
        first = output.strip().splitlines()[0] if output.strip() else ""
        print(f"warning: git commit failed in {layer.root}: {first}", file=sys.stderr)

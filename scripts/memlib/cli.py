"""memctl command-line interface."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from datetime import date
from pathlib import Path

import yaml

from . import audit, clock, evaluate, events, gate, hot, inbox, lifecycle, recall, store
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
    if hits:
        recall.record_usage(hits)
        if args.full:
            output = "\n".join(f"# {hit.layer.name}:{hit.card.id}\n{C.dump(hit.card)}" for hit in hits)
        else:
            output = "\n".join(recall.format_line(hit.card) for hit in hits)
    else:
        output = "（没有匹配的记忆）"
    print(output)
    events.record("recall", keywords=args.keywords, hits=len(hits), tokens=hot.estimate_tokens(output))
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
        print("removed" if inbox.done(args.transcript, reason=args.reason) else "not queued")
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


@contextlib.contextmanager
def _env_overrides(**values):
    saved = {name: os.environ.get(name) for name in values}
    try:
        for name, value in values.items():
            if value is not None:
                os.environ[name] = value
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def cmd_eval(args, cwd, today):
    today_override = args.today.isoformat() if args.today else None
    with _env_overrides(MEMORY_HOME=args.memory_home, MEMCTL_TODAY=today_override):
        project = Path(args.project) if args.project else cwd
        try:
            result = evaluate.run(project, clock.today(), clock.now(), cases_path=args.cases)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(evaluate.render(result, evaluate.load_baseline()))
        if args.save_baseline:
            evaluate.save_baseline(result)
        return 0


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid date {text!r}; use YYYY-MM-DD") from None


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
    p.add_argument("--reason", default="done")
    p.set_defaults(func=cmd_inbox)

    sub.add_parser("lint").set_defaults(func=cmd_lint)

    p = sub.add_parser("eval")
    p.add_argument("--cases")
    p.add_argument("--memory-home")
    p.add_argument("--project")
    p.add_argument("--save-baseline", action="store_true")
    p.add_argument("--json", action="store_true")
    p.add_argument("--today", type=_iso_date, help="pin today's date (YYYY-MM-DD) for this run only")
    p.set_defaults(func=cmd_eval)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, Path.cwd(), clock.today())
    except (lifecycle.LifecycleError, store.StoreError, C.CardError, OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

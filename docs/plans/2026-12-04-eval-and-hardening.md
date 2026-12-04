# memory-system follow-up: hardening + evaluation layer

> **For agentic workers:** executed task-by-task with superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax. Tests first for every behavior change.

**Goal:** Close the remaining correctness gaps, make inbox removals auditable, document the card lifecycle, and add an evaluation layer that measures retrieval quality, wrong-memory rate, correction trend and token budget.

**Spec:** `docs/specs/2026-12-04-memory-system-design.md` §16–§17 (added 2026-12-04), plus the original sections.

**Base:** branch `feat/memory-system` at `be00653` (209 tests passing).

## Global Constraints

Same as `docs/plans/2026-12-04-memory-system.md` Global Constraints, in particular: UTF-8 everywhere; no `shell=True`; hooks never raise, exit 0, print ASCII JSON; library errors English, user-facing reports Chinese; `MEMORY_HOME` / `MEMCTL_TODAY` test overrides; commit after every task. New log/state files in the personal layer must be added to the `.gitignore` that `store.init_layer(git=True)` writes.

---

### Task 13: Correctness fixes and dependency declaration

**Files:** `scripts/memlib/inbox.py`, `scripts/hooks/stop_hook.py`, `scripts/hooks/session_start_hook.py`, new `requirements.txt`, `SKILL.md`, tests in `tests/test_hooks.py`, `tests/test_inbox.py`.

- [ ] **13.1 Hook state temp-file collision.** `save_hook_state` writes `hook-state.json.<pid>.tmp` (unique per process), then `os.replace`; on `PermissionError` retry up to 3 times with 50 ms sleeps, then give up (remove the tmp file) and re-raise. In `stop_hook.handle`, a failure while saving state must not discard an already-decided `followup_message`: catch the save error, log it to `hook-errors.jsonl`, and still return the response. Update the `.gitignore` written by `store.init_layer` to ignore `hook-state.json.*.tmp` (keep the old `hook-state.json.tmp` line). Tests: tmp name contains the pid; a monkeypatched `os.replace` raising PermissionError twice then succeeding → state saved; always raising → `handle` still returns the follow-up and an error is logged; no tmp file left behind.
- [ ] **13.2 Pending flag after an aborted follow-up.** Replace "if pending: clear and skip detection" with: when `pending` is true, locate the last user turn in the transcript for which `signals.is_memory_followup` is true; run detection (and correction flagging) only on turns after it; clear `pending`. If no follow-up turn is found (it never got recorded), run detection on all fresh turns. The follow-up turn itself and the assistant reply to it must never re-trigger. Tests: (a) normal completed follow-up → `{}` as today; (b) follow-up aborted (stop called with `status: aborted` in between, state stays pending), then a user turn "记住：日志在 E:\debug\bin" → next completed stop returns a new follow-up; (c) after an aborted follow-up, a correction turn flags recalled cards.
- [ ] **13.3 Declare PyYAML.** Add `requirements.txt` with `PyYAML>=6.0` (runtime) and a comment line noting `pytest` is dev-only. In both hooks, when the memlib import fails with `ModuleNotFoundError` for `yaml`, the logged error message starts with `missing dependency PyYAML: run python -m pip install -r <skill dir>/requirements.txt`. Add an "安装" section near the top of `SKILL.md` with that pip command and `python $M init`. Test: subprocess run of a hook copy whose `memlib` import raises `ModuleNotFoundError("No module named 'yaml'", name="yaml")` (e.g. a stub `memlib/__init__.py` in a temp dir) logs the hint and still prints `{}`.
- [ ] **13.4** Full suite green; commit `fix: hook state races, aborted follow-ups, declare PyYAML`.

### Task 14: Auditable inbox and lifecycle documentation

**Files:** `scripts/memlib/inbox.py`, `scripts/memlib/cli.py`, `SKILL.md`, tests in `tests/test_inbox.py`, `tests/test_cli.py`.

- [ ] **14.1** `inbox.done(transcript, reason="done")` and `inbox.prune(today)` append one line per removed entry to the personal layer's `audit.jsonl` via `store.append_log(store.personal_root(), "audit.jsonl", {...})` with `action` = `inbox-done` / `inbox-prune`, `transcript`, `reason` (`done` / `expired` / `malformed`), and the removed entry's original `ts` and `signals` when present. No line when nothing is removed. `memctl inbox done <path> [--reason TEXT]` passes the reason through. The stop hook's dedupe in `inbox.add` is not a removal and writes nothing. Tests for each action and reason, and that `audit.run` / `_last_review_ts` tolerate these entries (they have no `id`).
- [ ] **14.2** `SKILL.md`: add the lifecycle table from spec §17 (状态 / 目录 / 参与检索 / 清理) and one sentence that raw transcripts are Cursor's files and are never deleted by memctl, with evidence excerpts embedded in cards. Add `--reason` to the `inbox done` row.
- [ ] **14.3** Full suite green; commit `feat: audit inbox removals and document card lifecycle`.

### Task 15: Evaluation layer

**Files:** new `scripts/memlib/events.py`, new `scripts/memlib/evaluate.py`, `scripts/memlib/cli.py`, `scripts/hooks/session_start_hook.py`, `scripts/hooks/stop_hook.py`, `scripts/memlib/store.py` (.gitignore entry), new `tests/eval/` corpus, new `tests/test_events.py`, `tests/test_evaluate.py`, `SKILL.md`.

**Interfaces (produce):**
- `events.EVENTS = "events.jsonl"`; `events.record(kind: str, **fields) -> None` (appends to personal root via `store.append_log`; never raises — swallow `OSError`); `events.read(since: datetime | None = None, kind: str | None = None) -> list[dict]` (skips malformed entries).
- `evaluate.load_cases(path) -> list[dict]` (YAML list; each `{task: str, keywords: [str], expect: [str], path?: str}`; raises `ValueError` on bad shape).
- `evaluate.retrieval(cases, cwd, today, k=recall.DEFAULT_LIMIT) -> dict` with `cases, positives, negatives, hit_at_1, hit_at_k, mrr, false_recall, misses: [task], false_hits: [task]`.
- `evaluate.wrong_memory(cwd, now, window_days=30) -> dict` with `hit_cards, bad_cards, rate, bad: [id]` (bad = hit in window and, after its first hit in the window, an audit entry for that id with action in `flag, superseded, retired, demote`; read audit logs of all layers from `store.layers(cwd)`).
- `evaluate.corrections(now, weeks=8) -> dict` with `weekly: [{week: "YYYY-Www", count}]` (oldest first, zero-filled) and `repeated_subjects: [subject]` (subjects in ≥ 2 correction events).
- `evaluate.tokens(now, window_days=30, target=450) -> dict` with `inject_avg, inject_max, inject_within_target, recall_avg, recall_zero_hit_rate, inject_samples, recall_samples` (None when no samples).
- `evaluate.run(cwd, today, now, cases_path=None) -> dict` combining the above (`retrieval` only when cases given); `evaluate.render(result, baseline=None) -> str` Chinese report with deltas vs baseline; `evaluate.save_baseline(result) / load_baseline()` using `eval-baseline.json` in the personal root.

**Steps:**
- [ ] **15.1 Events.** Implement `events.py`. Wire: `cmd_recall` records `recall` (keywords, hits count, tokens = `hot.estimate_tokens` of the printed output; also when 0 hits); `session_start_hook.handle` records `inject` (tokens of `additional_context`, `hot_lines` = number of hot lines, 0 on fallback); `stop_hook.handle` records `correction` when a correction signal is seen (`conversation`, `flagged` ids returned by `flag_review`, `subjects` of those cards). Add `events.jsonl` and `eval-baseline.json` to the `.gitignore` written by `init_layer`. Event recording must never break the caller. Tests.
- [ ] **15.2 Synthetic corpus.** `tests/eval/personal/cards/*.md` and `tests/eval/project/.cursor/memory/cards/*.md`: at least 15 valid published cards covering all six types, several near-duplicate subjects/triggers (to make ranking matter), one project card overriding a personal subject, one glob-scoped project card, one stale and one low-confidence card (must never be returned). `tests/eval/cases.yaml`: at least 20 cases, of which at least 4 negatives (`expect: []`) and at least 2 with `path`. Keywords should be what an agent would plausibly pass (mix of Chinese and English, not copied verbatim from triggers in every case). Cards must pass `memctl lint` against that corpus.
- [ ] **15.3 Metrics.** Implement `evaluate.py` per the interfaces. `tests/test_evaluate.py`: copy the corpus into `tmp_path`, point `MEMORY_HOME` at the copy and cwd at the project copy, run `retrieval` and assert hit@k ≥ 0.85, hit@1 ≥ 0.6, false_recall ≤ 0.2. If the corpus fails these thresholds with the current recall, do NOT change recall or weaken the thresholds — report the numbers and failing cases as DONE_WITH_CONCERNS. Unit tests for `wrong_memory`, `corrections`, `tokens` with hand-written usage/audit/events logs (fixed timestamps), including empty-log cases.
- [ ] **15.4 CLI.** `memctl eval [--cases FILE] [--memory-home DIR] [--project DIR] [--save-baseline] [--json]`. `--memory-home` sets `MEMORY_HOME` for this invocation; `--project` sets cwd for layer discovery. Prints `evaluate.render` (or JSON). `--save-baseline` saves after printing. Exit 0; exit 1 with `error:` on bad case files. Test via `cli.main` with the corpus.
- [ ] **15.5 SKILL.md.** Add `eval` to the command table and a short "评估" section: run `python $M eval` during `/memory-system audit`; after changing cards or recall, run `python $M eval --cases <用例文件> --memory-home <样例库>` and compare with the baseline.
- [ ] **15.6** Full suite green; commit `feat: evaluation layer (events, eval metrics, synthetic retrieval benchmark)`.

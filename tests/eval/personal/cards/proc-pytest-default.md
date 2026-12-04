---
id: proc-pytest-default
type: procedure
scope: global
subject: tests.run-command
triggers:
- pytest
- 测试
- test
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-proc-pytest-default.jsonl#L3
  excerpt: 测试就用 pytest -q 跑
  sha: 40b160bdc116
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-02-18
---
跑测试默认用 pytest -q，失败时再加 -x 定位第一个错误。

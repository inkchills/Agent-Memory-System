---
id: proc-pytest-project
type: procedure
scope: project
subject: tests.run-command
triggers:
- pytest
- 测试
- test
- MEMCTL_TODAY
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-proc-pytest-project.jsonl#L11
  excerpt: 这个项目测试要先设 MEMCTL_TODAY 再跑 pytest
  sha: a529390ef849
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-02-18
---
本项目跑测试用 python -m pytest tests -x，并先设置 MEMCTL_TODAY 固定日期，否则过期判断会随真实日期漂移。

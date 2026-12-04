---
id: fact-project-python
type: fact
scope: project
subject: project.python-version
triggers:
- python 版本
- python version
- requires-python
value: '3.11'
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-fact-project-python.jsonl#L3
  excerpt: requires-python = ">=3.11"
  sha: aa7c5d87614c
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-01-19
---
本项目要求的 Python 版本，写在 pyproject 的 requires-python 里。

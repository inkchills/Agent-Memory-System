---
id: fact-python-path
type: fact
scope: global
subject: tool.python-path
triggers:
- python
- 解释器
- interpreter
value: C:\Python311\python.exe
verify:
  cmd: where python
  expect: python
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-fact-python-path.jsonl#L1
  excerpt: C:\Python311\python.exe
  sha: a06e30aee820
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-01-19
---
本机默认 Python 解释器的安装路径。

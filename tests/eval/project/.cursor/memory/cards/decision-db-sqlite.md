---
id: decision-db-sqlite
type: decision
scope: project
subject: storage.database
triggers:
- 数据库
- database
- sqlite
- postgres
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-decision-db-sqlite.jsonl#L14
  excerpt: 就用 SQLite 吧，别上 Postgres，单机工具没必要
  sha: ea70a47e400f
created: 2026-11-20
last_verified: 2026-11-20
review_after: null
---
本项目存储选用 SQLite 而不是 Postgres，因为这是单机工具，不想额外运行数据库服务。

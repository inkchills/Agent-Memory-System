---
id: pref-structlog
type: preference
scope: project
subject: logging.style
triggers:
- logging
- 日志格式
- structlog
- print
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-pref-structlog.jsonl#L9
  excerpt: 日志统一 structlog，别留 print
  sha: 13c1deaf6d90
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-05-19
---
本项目日志用 structlog 输出 JSON 行，调试用的 print 不要留在提交里。

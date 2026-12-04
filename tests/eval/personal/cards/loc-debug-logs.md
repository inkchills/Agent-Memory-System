---
id: loc-debug-logs
type: location
scope: global
subject: logs.debug-dir
triggers:
- 日志
- log
- debug
path: E:\debug\bin\logs
kind: log
origin: user-directed
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-loc-debug-logs.jsonl#L9
  excerpt: 调试日志都在 E:\debug\bin\logs 下面
  sha: 510d9b620bd8
created: 2026-11-20
last_verified: 2026-11-20
review_after: null
---
调试日志输出到这个目录，按日期分文件。

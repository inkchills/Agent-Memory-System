---
id: pitfall-api-timeout
type: pitfall
scope: src/api/**
subject: api.request-timeout
triggers:
- api
- timeout
- 超时
- requests
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-pitfall-api-timeout.jsonl#L17
  excerpt: 又卡死了，api 里的请求一定要加 timeout
  sha: a020fa4c21f0
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-02-18
---
src/api 下的 HTTP 调用必须显式传 timeout=10，因为上游服务偶尔挂起会把整个请求卡住。

---
id: loc-anthropic-key
type: location
scope: global
subject: secret.anthropic-api-key
triggers:
- anthropic
- claude
- api key
- 密钥
path: C:\keys\anthropic.env
kind: secret
origin: user-directed
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-loc-anthropic-key.jsonl#L6
  excerpt: claude 的 key 在 C:\keys\anthropic.env
  sha: 8b859cbc7f95
created: 2026-11-20
last_verified: 2026-11-20
review_after: null
---
Anthropic（Claude）的 API key 存在这个文件里，只读路径，不要把值复制出来。

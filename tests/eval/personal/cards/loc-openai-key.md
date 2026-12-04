---
id: loc-openai-key
type: location
scope: global
subject: secret.openai-api-key
triggers:
- openai
- api key
- 密钥
path: C:\keys\openai.env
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
- source: transcript:eval-loc-openai-key.jsonl#L3
  excerpt: OpenAI 的 key 放在 C:\keys\openai.env，记住
  sha: 6b6934a278ba
created: 2026-11-20
last_verified: 2026-11-20
review_after: null
---
OpenAI 的 API key 存在这个文件里，只读路径，不要把值复制出来。

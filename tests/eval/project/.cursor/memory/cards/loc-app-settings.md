---
id: loc-app-settings
type: location
scope: project
subject: config.app-settings
triggers:
- 配置
- config
- settings
path: config/settings.yaml
kind: config
origin: agent-found
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-loc-app-settings.jsonl#L5
  excerpt: 配置都在 config/settings.yaml 里
  sha: 99b6b86cbd0b
created: 2026-11-20
last_verified: 2026-11-20
review_after: null
---
应用的运行配置集中在这个 YAML 文件里，改端口、开关功能都在这里。

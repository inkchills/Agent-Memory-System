---
id: pitfall-ps-profile-slow
type: pitfall
scope: global
subject: powershell.profile-startup
triggers:
- profile
- 启动慢
- terminal startup
status: published
confidence: low
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-pitfall-ps-profile-slow.jsonl#L3
  excerpt: 终端启动好慢，可能是 profile 的问题
  sha: 572e9396997e
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-02-18
---
PowerShell 配置文件里加载模块太多会让终端启动很慢，可以考虑延迟加载。

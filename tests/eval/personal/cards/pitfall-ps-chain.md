---
id: pitfall-ps-chain
type: pitfall
scope: global
subject: powershell.command-chaining
triggers:
- powershell
- '&&'
- 命令串联
- chain
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-pitfall-ps-chain.jsonl#L7
  excerpt: 别再用 && 了，PowerShell 里报错，用分号
  sha: 96e8b62808b1
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-02-18
---
Windows PowerShell 5 不支持用 && 串联命令，要改用分号分隔，因为 && 会直接报语法错误。

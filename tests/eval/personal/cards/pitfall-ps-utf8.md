---
id: pitfall-ps-utf8
type: pitfall
scope: global
subject: powershell.output-encoding
triggers:
- powershell
- 乱码
- utf8
- 编码
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-pitfall-ps-utf8.jsonl#L4
  excerpt: PowerShell 输出中文又乱码了，记住以后先 chcp 65001
  sha: 7b1da7ab3f75
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-02-18
---
在 PowerShell 里运行会输出中文的命令前，先执行 chcp 65001 并把 [Console]::OutputEncoding 设为 UTF8，否则中文会乱码。

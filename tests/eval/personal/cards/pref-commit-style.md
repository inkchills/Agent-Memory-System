---
id: pref-commit-style
type: preference
scope: global
subject: git.commit-message
triggers:
- commit
- 提交信息
- conventional commits
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-pref-commit-style.jsonl#L5
  excerpt: 以后 commit message 都用 conventional commits，英文
  sha: b328645ae365
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-05-19
---
提交信息使用 conventional commits 格式（feat/fix/docs 前缀），标题用英文写，不超过 72 个字符。

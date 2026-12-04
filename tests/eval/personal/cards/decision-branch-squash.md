---
id: decision-branch-squash
type: decision
scope: global
subject: git.branch-workflow
triggers:
- 分支
- branch
- squash
- merge
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-decision-branch-squash.jsonl#L6
  excerpt: 以后分支合并都 squash，主干要干净
  sha: 4966c4f70ef1
created: 2026-11-20
last_verified: 2026-11-20
review_after: null
---
个人项目一律在 feat/ 分支开发，合并回主干前 squash，因为主干历史要保持一条直线。

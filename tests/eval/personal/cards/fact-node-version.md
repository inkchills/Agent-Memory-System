---
id: fact-node-version
type: fact
scope: global
subject: tool.node-version
triggers:
- node
- nodejs
- node 版本
value: v20.19.5
verify:
  cmd: node --version
  expect: ^v20\.
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-fact-node-version.jsonl#L1
  excerpt: v20.19.5
  sha: 40811d7435f7
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-01-19
---
本机全局安装的 Node 运行时版本。

---
id: proc-venv-activate
type: procedure
scope: global
subject: venv.activate
triggers:
- venv
- 虚拟环境
- activate
- 执行策略
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-proc-venv-activate.jsonl#L8
  excerpt: 激活 venv 报禁止运行脚本，记住先改执行策略
  sha: 8051682bdc77
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-02-18
---
在 PowerShell 里用 .venv\Scripts\Activate.ps1 激活虚拟环境；如果提示禁止运行脚本，先执行 Set-ExecutionPolicy -Scope CurrentUser RemoteSigned。

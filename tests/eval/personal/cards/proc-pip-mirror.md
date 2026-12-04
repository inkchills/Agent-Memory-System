---
id: proc-pip-mirror
type: procedure
scope: global
subject: pip.index-mirror
triggers:
- pip
- 镜像
- mirror
- 安装慢
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-proc-pip-mirror.jsonl#L4
  excerpt: pip 太慢了，以后都用清华的源
  sha: 2e96704daf70
created: 2026-11-20
last_verified: 2026-11-20
review_after: 2027-02-18
---
pip 安装依赖很慢时加 -i https://pypi.tuna.tsinghua.edu.cn/simple 走清华源，因为公司网络直连 PyPI 经常超时。

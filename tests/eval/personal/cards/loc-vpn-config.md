---
id: loc-vpn-config
type: location
scope: global
subject: vpn.client-config
triggers:
- vpn
- openvpn
path: C:\vpn\client.ovpn
kind: config
origin: user-directed
status: stale
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-loc-vpn-config.jsonl#L2
  excerpt: vpn 配置在 C:\vpn\client.ovpn
  sha: 109b768e6a2f
created: 2026-11-20
last_verified: 2026-11-20
review_after: null
---
VPN 客户端配置文件的位置。

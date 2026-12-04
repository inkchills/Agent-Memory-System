---
id: loc-video-transcoder
type: location
scope: global
subject: tool.video-transcoder
triggers:
- 视频转码
- transcode
path: D:\tools\ffmpeg\bin\ffmpeg.exe
kind: tool
origin: user-directed
status: published
confidence: high
pinned: false
publish_mode: manual
supersedes: []
superseded_by: null
needs_review: false
evidence:
- source: transcript:eval-loc-video-transcoder.jsonl#L4
  excerpt: ffmpeg 装在 D:\tools\ffmpeg\bin 下面
  sha: 829aa407e77c
created: 2026-11-20
last_verified: 2026-11-20
review_after: null
---
视频转码用的命令行工具装在这里。

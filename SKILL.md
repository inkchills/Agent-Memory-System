---
name: memory-system
description: 维护分层长期记忆：从聊天记录提炼经验卡、校验发布、审核、审计和退役。Use when a follow-up message starts with "[memory] 本轮对话", when the user runs /memory-system review or /memory-system audit, or asks to remember, review, audit or retire memories (记住、记忆审核、记忆审计、退役记忆).
---

# 记忆系统维护

日常检索不需要本 skill：会话开始时注入的 `[memory]` 使用说明不需要加载本 skill，按说明运行 `recall` 即可。本 skill 只用于写入和维护。

先定义（PowerShell）：

```powershell
$M = "$env:USERPROFILE\.cursor\skills\memory-system\scripts\memctl.py"
```

## 安装

需要 Python ≥ 3.11 和 PyYAML（hook 报 `missing dependency PyYAML` 就是缺这一步）。一次性执行：

```powershell
python -m pip install -r "$env:USERPROFILE\.cursor\skills\memory-system\requirements.txt"
python $M init
```

## 命令

| 命令 | 用途 |
|---|---|
| `python $M recall <关键词…> [--full]` | 检索 |
| `python $M candidate add <文件>` | 写入候选卡 |
| `python $M publish [--auto] <id>` | 发布（`--auto` 只用于指路卡和带 verify 的事实卡） |
| `python $M reject <id> --reason "<原因>"` | 拒绝候选卡 |
| `python $M supersede <旧id> <新候选id>` | 用新卡替代旧卡 |
| `python $M retire <id>` / `renew <id>` / `demote <id>` | 退役 / 续期 / 降置信度 |
| `python $M pin <id>` / `unpin <id>` | 置顶进热门区 |
| `python $M lint` | 发布前检查格式与冲突 |
| `python $M hot` | 预览常驻上下文 |
| `python $M audit [--mark-reviewed]` | 审计报告 / 记录一次审核完成 |
| `python $M eval [--cases <文件>] [--memory-home <目录>] [--project <目录>] [--save-baseline] [--json]` | 评估报告：检索命中率（需 `--cases`）、错误记忆率、纠正趋势、token 预算 |
| `python $M inbox list` / `inbox done <记录路径> [--reason "<原因>"]` | 待提炼队列（移除会写入个人层审计日志） |
| `python $M inbox prune` | 清理过期或格式损坏的待提炼记录 |
| `python $M init` | 初始化个人层（一次性） |
| `python $M init --project` | 在当前项目根目录启用项目层 |

## 硬规则

- 只能通过 memctl 修改记忆，不要直接编辑 `cards/`、`candidates/`、`archive/` 或任何日志。
- 证据摘录必须逐字复制自聊天记录或命令输出，`source` 写成 `transcript:<记录文件名>#L<行号>`。
- 永远不写密钥、token、密码的值。指路卡只写路径。
- 正文 1–5 句，写成"在 X 情况下做 Y，因为 Z"。事实卡正文不要重复 `value`。
- `scope: global` 进个人层；`project` 或路径通配（如 `src/api/**`）进项目层。密钥类指路卡只能是 `global`。
- 事实卡的 value 必须加引号写成字符串（如 "3.10"），否则会被按数字解析。
- 卡片 id 在个人层和项目层之间全局唯一。

## 卡片生命周期

| 状态 | 目录 | 参与 recall / 热门区 | 清理 |
|---|---|---|---|
| `candidate` | `candidates/` | 否 | 发布后移走；拒绝时删除并在审计日志留指纹 |
| `published` | `cards/` | 是（逾期 30 天或置信度 low 时否） | 无 |
| `stale` | `cards/` | 否 | 等审核时续期、替代或退役 |
| `superseded` / `retired` | `archive/` | 否 | 永久保留 |

原始聊天记录是 Cursor 的文件，memctl 从不删除；证据摘录和 hash 在发布时已写入卡片，原记录缺失不影响追溯。

## 写入门控

至少满足一条才写：
1. 用户明确说要记住（记住 / 以后都 / 别再 / 下次）。
2. 同一问题在两次以上会话出现。
3. 用户纠正了 agent，且这个纠正以后还会用到。
4. 明确拍板的决策及理由。
5. 指路或事实，且符合下面的自动通道条件。

任一条成立就不写：
1. 只对这次任务有用。
2. 看代码、文档或 `--help` 就能直接得到。
3. 未经用户确认、也未被验证的推测。
4. 含密钥、token、密码或个人隐私的值。
5. 拿不出证据摘录。

指路卡：用户指过的路径，或高价值类别（凭据、配置、日志目录、数据集、文档入口、外部工具安装位置）→ 写；普通源码、临时文件、一次性下载、本次任务产物 → 不写。

## 卡片模板

通用（preference / procedure / pitfall / decision）：

```markdown
---
id: pitfall-powershell-utf8
type: pitfall
scope: global
subject: powershell.output-encoding
triggers: [powershell, 乱码, utf8]
confidence: high
evidence:
  - source: transcript:<uuid>.jsonl#L12
    excerpt: "<逐字摘录>"
---
在 PowerShell 中运行会输出中文的命令前，先设置 UTF8 输出编码，因为默认代码页会导致乱码。
```

指路卡（location）额外字段：`path`、`kind`（secret / config / log / data / docs / tool）、`origin`（user-directed / agent-found）。`publish --auto` 要求 `path` 当场存在。

```yaml
id: location-debug-logs
type: location
scope: global
subject: logs.debug-dir
triggers: [日志, log, debug]
path: 'E:\debug\bin'
kind: log
origin: user-directed
evidence:
  - source: transcript:<uuid>.jsonl#L3
    excerpt: "<逐字摘录>"
```

事实卡（fact）额外字段：

```yaml
value: "v20.19.5"
verify:
  cmd: 'node --version'   # 只允许：<工具> --version|-v|version、where/which <名字>、git config --get <键>、Test-Path <~\开头或带盘符的绝对路径，不含 ? * %>、port <端口>
  expect: '^v20\.'
```

事实卡的 `value` 必须是先实际运行 `verify.cmd` 得到的第一行输出。
- `Test-Path` 的值是 `True`/`False`；`port` 的值是 `open`/`closed`。
- 在 PowerShell 里用 `where.exe <名字>` 取值，但卡片里写 `where <名字>`。
- 任何含反斜杠的值（路径类 value、`verify.cmd`、`verify.expect` 等）都用单引号包住、反斜杠不要加倍（如 `'C:\Program Files\nodejs\node.exe'`、`'Test-Path C:\keys\a.env'`）；不要用双引号，双引号里的 `\n` 等会被当成转义。
- 若 `publish --auto` 报 `verify output '…' does not equal value`，把报错里引号中的输出改作 value 后重新提交（先 `reject` 旧候选，再用新 id `candidate add`；只改 value、正文不变也可以）。报错里引号中的输出是 Python repr，里面的 `\\` 要还原成单个 `\` 再写入。

## 流程一：即时提炼（消息以 `[memory]` 开头）

1. 读取消息给出的聊天记录文件（每行一个 JSON；用户发言在 `<user_query>` 中）。信号摘要里的 `L<数字>` 就是行号（从 1 开始计数），据此找到对应 `<user_query>` 所在行，并用于 evidence 的 `#L<行号>`。
2. 逐条按"写入门控"判断；不值得记的直接跳过。
3. 每张卡用文件编辑工具写到临时文件 `$env:TEMP\memory-<id>.md`（UTF-8；不要用 PowerShell 的 `>` 或 `Out-File`，它们会写成 UTF-16），再运行 `candidate add`。
4. 指路卡、带 verify 的事实卡：运行 `publish --auto <id>`；失败则保留为候选，并记下失败原因。
5. 其他类型保持候选，不要发布。
6. 用 1–3 句话告诉用户：自动发布了哪些、留了哪些候选。都不值得记时只回复"无需记忆"。

这一轮不要做与记忆无关的事。

## 流程二：批量审核（/memory-system review）

1. 运行 `audit`。先列出"自上次审核以来自动发布"的卡，问用户是否撤销（撤销 = `retire`）。
2. 运行 `inbox list`，逐个读取记录，按流程一第 2–3 步产出候选卡；每条处理完运行 `inbox done <路径>`。
3. 对每张候选卡展示：一句话摘要、证据摘录、冲突提示。用 AskQuestion 让用户选：发布 / 修改后发布 / 拒绝。有冲突时用 `supersede`，拒绝时用 `reject --reason`。"修改后发布" = `reject` 原候选（理由写"按用户修改重写"），再用新 id `candidate add` 改好的卡并发布。正文不变也可以，只要改了 `type`/`scope`/`subject`/`value`/`path`/`verify` 之一；只改 `triggers`、`confidence` 等其他字段会被当作相同内容拒绝。
4. 对"待复核""已到复核期"的卡，问用户：仍然正确（`renew`）/ 需要修改（写新卡后 `supersede`）/ 不再可靠（`demote`）/ 退役（`retire`）。
5. 全部处理完后运行 `audit --mark-reviewed`。

## 流程三：审计（/memory-system audit）

运行 `audit`，向用户转述报告。脚本已自动处理的失效（路径不存在、验证命令不可用）只需告知；其余每一项都先问用户再处理。

同时运行 `python $M eval`，把错误记忆率、重复出错的主题和 token 预算一并转述给用户。

## 评估

- `eval` 不带 `--cases` 时只读真实日志（`usage.jsonl`、`audit.jsonl`、`events.jsonl`）。
- 修改卡片或 recall 逻辑后，运行 `python $M eval --cases <用例文件> --memory-home <样例库>`（样例库即个人层目录；项目层用 `--project <项目目录>`），与基线对比；结果满意后加 `--save-baseline` 存为新基线。
- 本仓库自带的样例：`--cases tests\eval\cases.yaml --memory-home tests\eval\personal --project tests\eval\project`。样例卡片按 2026-12-04 编写，要加 `--today 2026-12-04`，否则卡片会随真实日期逾期。`--today` 只作用于这一次 `eval`；不要在 shell 里设 `MEMCTL_TODAY`，它会让之后真实的 renew、publish、audit 用错日期。

## 派发子 agent

如果子 agent 没有收到 `[memory]` 说明，在派发的任务说明里加一行：
"需要找文件、密钥、配置或环境信息时，先运行 `python "<memctl.py 完整路径>" recall <关键词>`。"

# 记忆系统设计（memory-system）

日期：2026-12-04
状态：待评审

## 1. 目标与原则

为 Cursor agent 提供一套"分层检索、写入门控、来源可查、冲突可替、过期可忘"的长期记忆。

- 聊天记录是原料和审计证据，不是记忆仓库；长期记忆只存放提炼后的经验卡。
- 记忆放在上下文之外，按需检索；常驻上下文只有约 450 tokens（使用说明 + 热门区）。
- 使用不限次数、不限场所；任何能执行 shell 命令的 agent 都能检索。
- 写入从严：除两类可机器验证的卡（指路卡、事实卡）外，发布都需用户确认。
- 只追加、不删除：替代与退役都保留可追溯的链条。

## 2. 非目标（第一版）

- 不做向量检索；关键词 + 作用范围匹配足够，卡片规模到数百张时再评估。
- 不删除、不改写 Cursor 自身的聊天记录文件。
- 不做多人协作的审批流；项目层随仓库提交，按普通代码评审处理。

## 3. 组件总览

| 组件 | 位置 | 职责 |
|---|---|---|
| 两层记忆仓库 | 个人层 `~/.cursor/memory/`；项目层 `<仓库>/.cursor/memory/` | 存放卡片、候选、归档、日志 |
| `memctl` 命令行 | `~/.cursor/skills/memory-system/scripts/memctl.py`，外加 PATH 上的 `memctl.cmd` 入口 | 所有确定性操作：检索、校验、发布、索引、审计、过期扫描 |
| 常驻注入 | 实现方式见 §13 的待验证事项 | 使用说明（约 150 tokens）+ 热门区（≤ 300 tokens） |
| `stop` hook | 用户级 `~/.cursor/hooks.json` | 信号判断：有信号则追问一轮提炼候选卡，否则入队 |
| skill | `~/.cursor/skills/memory-system/SKILL.md` | 维护流程：批量提炼、确认发布、审计、退役；日常使用不加载 |

agent 不直接写 `cards/`、`archive/` 和日志文件，只能通过 `memctl` 修改。

## 4. 存储布局

两层结构相同：

```
memory/
├── cards/            # 已发布卡片
├── candidates/       # 待审候选卡
├── archive/          # 被替代或退役的卡，只进不出
├── hot.md            # 热门区，由 memctl 生成
├── inbox.jsonl       # 待批量提炼的聊天记录队列（只存路径和信号）
├── usage.jsonl       # recall 命中记录（卡 id、项目、时间）
└── audit.jsonl       # 只追加的状态变更日志
```

个人层用 git 管理。项目层随所在仓库提交。

## 5. 卡片模型

一张卡一个 markdown 文件，文件名即 `id`。

### 5.1 通用字段

```yaml
id: pitfall-powershell-utf8
type: pitfall            # preference | procedure | pitfall | fact | decision | location
scope: global            # global | project | 路径通配（如 src/api/**）
subject: powershell.output-encoding   # 冲突检测的键
triggers: [powershell, 乱码, utf8]
status: published        # candidate | published | superseded | retired | stale
confidence: high         # high | medium | low
pinned: false
publish_mode: manual     # manual | auto
evidence:
  - source: transcript:<uuid>#L120-L134
    excerpt: "原文摘录"
    sha: <excerpt 的 sha256 前 12 位>
supersedes: []
superseded_by: null
created: 2026-12-03
last_verified: 2026-12-03
review_after: 2027-03-03
needs_review: false
```

正文 1–5 句，写成指令句："在 X 情况下做 Y，因为 Z"。

### 5.2 类型与复核期

| 类型 | 默认复核期 | 发布通道 | 发布前验证 |
|---|---|---|---|
| preference | 180 天 | 人工 | 用户确认 |
| procedure | 90 天 | 人工 | 脚本检查涉及的命令和路径是否存在，再由用户确认 |
| pitfall | 90 天 | 人工 | 同上 |
| decision | 不过期，只能被替代 | 人工 | 用户确认 |
| fact | 60 天，审计时重新验证 | 带 `verify` 时可自动 | 脚本执行验证命令 |
| location | 无固定期，审计时检查路径 | 可自动 | 脚本检查路径存在 |

### 5.3 指路卡（location）专有字段

```yaml
path: ~/.config/secrets/openai.env
kind: secret             # secret | config | log | data | docs | tool
origin: user-directed    # user-directed | agent-found
```

指路卡只记录路径，绝不记录值。

### 5.4 事实卡（fact）专有字段

```yaml
verify:
  cmd: "node --version"
  expect: "^v20\\."      # 正则
value: "v20.19.5"
```

`value` 必须与 `memctl` 自己执行 `verify.cmd` 得到的输出一致。

## 6. 流水线

### 6.1 提炼

两个入口，都只产出 `candidates/` 下的候选卡（自动发布通道见 §6.3）：

1. **hook 即时提炼**：`stop` hook 读取本次聊天记录，用规则判断信号；命中则返回一条追问消息（`loop_limit: 1`），让 agent 按 skill 的门控标准提炼候选卡。信号包括：
   - 用户表达"记住 / 以后都 / 别再 / 下次"；
   - 用户纠正 agent（"不对 / 不是这样 / 错了"）；
   - 同一错误信息在会话中出现 ≥ 2 次；
   - 用户指路（"X 在 Y / 去 Y 找"）；
   - agent 询问过"X 在哪 / X 怎么做"。
2. **批量提炼**：未命中信号的会话写入 `inbox.jsonl`；用户运行 `/memory review` 时批量处理。

### 6.2 验证（写入门控）

候选卡至少满足一条收录理由，且不触犯任何拒收规则。

收录理由：
1. 用户明确表达要记住；
2. 同一问题在 ≥ 2 次会话出现；
3. 用户纠正过 agent，且该纠正可复用；
4. 明确的决策及理由；
5. 符合 §6.3 自动通道条件的指路或事实。

拒收规则：
1. 只对本次任务有用；
2. 可从代码、文档或 `--help` 直接得到；
3. agent 未经确认或验证的推测；
4. 含密钥、token、密码或个人隐私（由脚本硬拦）；
5. 没有证据摘录。

指路卡的额外取舍：
- 记录：用户指过的路径；高价值类别（凭据、配置、日志目录、数据集、文档入口、外部工具安装位置）。
- 忽略：普通源码文件；临时文件、一次性下载、本次任务产物；agent 找到但不属于高价值类别的文件。

### 6.3 发布

`memctl publish <id>`（人工通道）与 `memctl publish --auto <id>`（自动通道）共用以下硬检查，任一不过即拒绝：

- 格式完整，`id` 唯一；
- 至少一条证据，摘录与 hash 匹配；
- 敏感信息扫描通过（§11）；
- 正文 ≤ 5 句；
- 冲突检测通过（§8）。

自动通道的附加条件：
- 只接受 `location` 与带 `verify` 的 `fact`；
- `location`：路径当场存在；`kind: secret` 只能写入个人层；
- `fact`：验证命令在白名单内（§11），执行结果与 `value` 一致；
- 审计日志标记 `publish_mode: auto`；下次 `/memory review` 开头列出"自上次以来自动发布 N 张"，可逐张撤销。

人工通道：`/memory review` 把每张候选卡展示为"摘要 + 证据摘录 + 冲突提示"，用户选择发布、修改后发布或拒绝。被拒候选卡在审计日志记一行（含拒绝原因的摘要和 subject），同 subject、同内容再次提炼时跳过。

### 6.4 审计

`memctl audit` 输出报告：

- 失效的指路卡（路径不存在）与事实卡（验证不通过或命令不可用）；
- 到期、逾期的卡；
- 90 天未被命中的卡；
- 被标记 `needs_review` 的卡；
- 未裁决的冲突；
- 自动发布的卡；
- 常驻上下文的体积占用。

结果确定的失效会直接处理（§9）；其余处理动作逐项经用户确认后执行。

### 6.5 退役

退役 = 状态改为 `retired` 并移入 `archive/`，永不删除。

## 7. 检索与上下文预算

### 7.1 常驻部分（约 450 tokens）

1. **使用说明**（约 150 tokens）：告知记忆系统存在，并列出必须先运行 `memctl recall <关键词>` 的场景：
   - 要找某个文件、密钥或配置；
   - 要跑依赖环境的命令；
   - 开始一个陌生项目里的任务；
   - 即将向用户询问"X 在哪 / X 怎么做"。
2. **热门区**（≤ 300 tokens，由 `memctl hot` 生成）：所有 `pinned: true` 的卡 + 近 30 天命中最多的卡，按一行一卡的压缩格式填充至预算上限。置顶卡优先；置顶卡本身超预算时，`memctl` 拒绝新增置顶并提示。

### 7.2 按需检索：`memctl recall`

- 检索范围：个人层 + 当前项目的项目层（按当前工作目录向上查找 `.cursor/memory/`）。
- 过滤：只取 `status: published` 且作用范围覆盖当前路径的卡。
- 排序：triggers 与 subject 的关键词命中数 → 作用范围具体程度 → 最近命中时间。
- 合并：两层同 subject 时取项目层；同层中作用范围更具体者优先。
- 输出：默认最多 8 条，每条一行，例如：
  - `secret.openai-api-key → ~/.config/secrets/openai.env`
  - `[pitfall] PowerShell 输出中文前先设 UTF8，否则乱码`
- `--full`：输出整张卡（含证据）。
- 每次命中写入 `usage.jsonl`，只用于统计，不限制使用次数。

### 7.3 原始聊天记录

只在审计，或用户追问"这条记忆从哪来"时读取。

## 8. 冲突与替代

- 冲突定义：同一层中，同 `subject` 且作用范围重叠的已发布卡多于一张。
- 卡片不原地修改。替代 = 写新卡并在 `supersedes` 填旧卡 `id`；旧卡状态改为 `superseded`、写 `superseded_by`，移入 `archive/`。
- 自动替代仅限：
  - 指路卡旧路径已不存在、新路径存在；
  - 事实卡重新验证后输出变化（新卡的证据为新的命令输出）。
- 新旧指路卡路径都存在时，不自动替代，转为候选卡交用户裁决。
- 其余冲突一律转为候选卡交用户裁决；未声明 `supersedes` 的冲突卡拒绝发布。

## 9. 遗忘

| 对象 | 规则 |
|---|---|
| 普通卡到期 | 下次 `/memory review` 请用户续期、修改或退役；逾期 30 天未处理则移出热门区与检索结果，卡本身保留 |
| 90 天未命中 | 审计中建议退役 |
| 指路卡路径不存在 | 自动标记 `stale`，移出检索 |
| 事实卡验证命令不可用 | 自动标记 `stale`，移出检索 |
| `inbox.jsonl` 条目 | 超过 30 天未处理则清除 |
| 已归档卡 | 永久保留 |

## 10. 使用反馈

- `stop` hook 检测到"纠正"信号时，把本次会话时间窗内被 recall 命中的卡标记 `needs_review: true`。
- 下次 `/memory review` 时，这些卡优先展示；用户确认确实有误后，置信度降一级或直接替代；降到 `low` 的卡移出热门区与检索结果。
- 归因只能到"同一会话被命中"的粒度，因此由用户确认后才降级，不自动降级。

## 11. 安全

- **敏感值扫描**（发布时、对整张卡执行）：高熵字符串，常见密钥前缀（`sk-`、`AKIA`、`ghp_`、`xox`、`-----BEGIN`），`password|secret|token|key\s*[:=]\s*\S+` 等形式。命中即拒绝。
- **密钥类指路卡只能写入个人层**，`memctl` 拒绝把 `kind: secret` 写入项目层。
- **验证命令白名单**：只允许 `<工具> --version | -v | version`、`where`/`which`、`Test-Path`、`git config --get`、端口占用查询等只读形式；禁止管道、重定向、`;`、`&&`、`||`、命令替换；超时 5 秒。目的：被篡改或被污染的卡片不能借"验证"执行任意命令。
- 卡片正文和证据视为数据，`memctl` 不执行除白名单验证命令以外的任何内容。

## 12. `memctl` 命令清单

| 命令 | 作用 |
|---|---|
| `recall <关键词…> [--full] [--limit N]` | 检索 |
| `candidate add <文件>` | 写入候选卡（校验格式） |
| `publish <id>` / `publish --auto <id>` | 发布 |
| `reject <id> --reason <文本>` | 拒绝候选卡 |
| `supersede <旧id> <新id>` | 替代 |
| `retire <id>` | 退役 |
| `pin <id>` / `unpin <id>` | 置顶 |
| `hot` | 重建热门区 |
| `audit` | 审计报告 + 处理确定性失效 |
| `inbox add <记录路径> --signals <…>` / `inbox list` / `inbox prune` | 队列管理 |
| `lint` | 全量格式与一致性检查 |

所有修改类命令写 `audit.jsonl`；个人层的修改由 `memctl` 自动提交 git。

## 13. 待验证事项（实现第一步先做小验证）

1. `stop` hook 的输入是否包含聊天记录路径或会话 id；若不含，改为按修改时间定位最新的记录文件。
2. 常驻注入的载体：
   - 首选 `sessionStart` hook 注入上下文（可动态带上热门区）；
   - 若不支持，退回到 rule 文件，由 `memctl hot` 重写其内容；需确认全局（跨项目）rule 的文件位置。
3. 子 agent 是否继承常驻注入；若不继承，在派发说明中加"先运行 `memctl recall`"。
4. 聊天记录 jsonl 的结构，确定证据行号的定位方式。
5. Windows 下 hook 脚本的调用方式（`python` 直接调用 vs `.cmd` 包装）。

## 14. 测试策略

- `memctl` 用 pytest 覆盖：卡片解析与校验、敏感值扫描（正反例）、白名单命令判定（含注入尝试）、冲突检测、替代链、过期扫描、recall 排序与两层合并、热门区预算裁剪。
- hook 信号判断用若干份脱敏的样例记录做表驱动测试。
- 端到端：在临时目录建两层仓库，走一遍"候选 → 发布 → recall → 路径失效 → 审计标 stale"。

## 15. 第一版范围

包含：两层仓库、`memctl` 全部命令、`stop` hook 信号判断与入队、常驻注入、skill 维护流程。

暂缓：向量检索、跨机器同步、团队审批流、按使用效果自动调参。

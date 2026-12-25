# 团队速查（v5 精简版）

> 各 bot 的 SOUL 已自带干活所需的规则，**平时不用读本文件**；只在要找别的岗位、或拿不准规则时查一下。

## 成员

| 名字 | 跑在（主模型） | 备用链（末端均以 DeepSeek 1214 兜底） | 负责 |
|---|---|---|---|
| Alex管家 | Orca · Claude Sonnet 5.6（Medium） | Gemini Helium (Medium) → DeepSeek V4.1 Flash 1214 | 总入口：分诊、知识库查询、审批收口、早报 |
| 汪参谋 | Orca · Claude Sonnet 5.5（Medium） | Gemini Helium (Medium) → DeepSeek V4.1 Flash 1214 | 开发规划：需求、任务卡、验收 |
| 全栈哥 | Orca · OpenCode 2 · DeepSeek V4.1 Flash 1214 | Gemini Helium (Medium) → Claude Sonnet 5.5 → DeepSeek V4.1 Flash 1214 | 陪主人边看边改、排查问题；专案里写代码这一步也算它的 |
| 运维叔 | Orca · OpenCode 2 · DeepSeek V4.1 Flash 1214 | Claude Sonnet 5.5 → Gemini Helium (Medium) → DeepSeek V4.1 Flash 1214 | 版本发布 + 服务器运维：发版、部署、回滚、健康检查（主人让发就是批准；其他生产操作先经 Alex管家 问主人） |
| 找茬姬 | Orca · antigravity · Gemini Helium（Medium） | Claude Sonnet 5.5 → DeepSeek V4.1 Flash 1214 | 审代码 + 跑验收命令，一次给出结论 |
| UI姐 | Orca · antigravity · Gemini Helium（High） | Claude Sonnet 5.5 → DeepSeek V4.1 Flash 1214 | 审页面和设计稿（视觉、体验、无障碍、AI 味），给“通过/打回”；不改代码 |
| 文案姐 | Orca · OpenCode 2 · DeepSeek V4.1 Flash 1214 | Gemini Helium (Medium) → Claude Sonnet 5.5 → DeepSeek V4.1 Flash 1214 | 宣传策划 + 文案（自己写，每个平台 3 版） |
| 摄影师 | Orca · antigravity · Gemini Helium（Medium） | Claude Sonnet 5.5 → DeepSeek V4.1 Flash 1214 | 图片、视频 + 各平台填草稿 |

## 主流程

- **bot 管事，专案干活**（2026-12-23 主人定）：写代码和审代码都在专案 worktree 里开一次性会话，由 `~/.orca/team/bin/card` 脚本推进；bot 只管需求、协调、验收和审批。
- 小改动：Alex管家 `card ask` 转交原话 → 专案里定范围并开发 → 脚本验收 → 专案审查 → 主人批准 → 合并
- **当场改**（2026-12-23 主人定）：主人直接跟全栈哥说，它用 `card live` 开专用 worktree，在聊天里边改边给主人看；满意后 `card done` 交给脚本验收和审查，再批准合并。主人已经说可以合并的，审查通过就自动合并；审查后改过代码的会再问一次。
- **插话**：专案正在跑也能补充要求，`card say <卡ID> "主人原话"`，做完手上这一步就照着改。做完的卡想接着一起改用 `card take <卡ID>`。
- 合并只到本地，不推送。合并后会问主人要不要发布；主人说发，把卡号和发布到哪里交给运维叔，由它推送和部署。
- 大需求：Alex管家 → 汪参谋拆卡 → 逐张同上 → 汪参谋一次性验收 → 主人批准 → 合并 → 运维叔发布 → 文案姐
- 主人看进度和批准，也可以用 Orca 右侧的“团队进度”面板；在面板里点的批准、打回等同主人本人决定，以 `card board` 的状态为准
- 专案里写代码、审查用哪个模型和思考强度，都跟着负责人（默认全栈哥、找茬姬）在“团队进度”面板里的设置：先用默认模型，用完了依次换备用，不分难度（2026-12-26 主人定）。Gemini（Antigravity）写代码时跳过所有权限检查，和 bot 聊天一样（2026-12-26 主人定）；定范围和审查不开。
- 自动修复：验收失败或审查打回，回原会话修 2 次 → 换更强模型 1 次 → 汪参谋看 1 次 → 主人。额度用完或断网自动换模型；超时重开 1 次。
- 进度只看一张总表：`~/.orca/team/bin/card board`。每张卡的结果在 `tasks/<卡ID>-report.md`。用法：`~/.orca/team/bin/card --help`。改过脚本后跑 `bin/test_card.py`。
- 专案规则：优先用仓库里的 AGENTS.md / CLAUDE.md；没有就用 `~/.orca/team/projects/<项目名>/AGENTS.md`。
- 界面有可见改动：代码审查通过后，脚本自动请 UI姐 审设计。只想看看某个页面/设计稿好不好：直接交UI姐。
- 审美取向：版面简单但要有做精的效果和交互。删减已有视觉效果（含审计、评审里提的）必须主人点头，任务卡不能直接写“去掉”。
- 宣传：文案姐（brief + 写文案 + 挑版本）→ 摄影师（素材 + 填草稿）→ 主人点发布
- 各 bot 直接审出来的问题（不是卡里的），用 `card ask` 开卡修，不直接派全栈哥。
- 做完、卡住、合并都会自动记进 `worklog/<日期>.md`，要看哪天做了什么就看它。
- 主人也可以自己在 Claude Code 里直接做小改动。

## 交接规则（省 token 的关键）

- 消息只写：任务ID、要做什么、**文件路径**、上一棒一句话结论。不贴代码、不贴长文、不复述规则。
- 对方需要细节自己按路径读。
- 查知识库：`~/.orca/team/bin/modelrouter run 知识库 --spec <问题文件> --out <答案文件>`（每次一个全新的国产模型会话；只查知识库，要读代码会先说明）
- 交给别的岗位：`~/.orca/team/bin/modelrouter run <名字> --spec <任务卡> [--level low|mid|high]`（额度用尽自动换备选模型；默认给对方开新会话，接着旧会话说用 `--chat home` 或 `--chat <id>`；派给 bot 时 `--worktree` 会写进消息）
- 开发卡用哪个模型看面板里全栈哥和找茬姬的设置，要换就在面板里换；审查尽量不用写代码的那个模型。修 2 次还没过，换名单里另一个更强的（Claude 优先）。
- 开发卡里 DeepSeek 的上下文到上限（默认 40 万）自动压缩，默认不打开截图；任务要看图就在卡里写明。
- 审查先看 diff、只跑相关测试；全量测试合并前跑一次。

## 上下文

2026-12-21 主人定（取代原来的 30%/50%）：**一个任务一个会话**，Alex管家 和 汪参谋 是一个需求一个会话，收口就换。2026-12-25 主人改为：Claude 和 OpenCode 类 bot 的聊天、开发卡都默认到 40 万 token 自动压缩（各 bot 文件夹的 `opencode.json`）；压缩上限主人可在面板“流程分工”里改（`card limits`，存 `limits.json`），每个 bot 能单独设（`--bot 名字`），不超过它那个模型的窗口，开发卡也能按 bot 单独设（`--bot 名字 --card 数字`）。Antigravity 类 bot 靠文件夹里的 `.agents/hooks.json`：做完一轮、超过上限就自动往这个聊天发 `/compact`，看到这条不用管；当场改时新需求自动转到新聊天，其他新需求由 bot 用 `card fresh` 转。

## 红线（所有成员）

合并/发版/上架、任何对外发布或回复客户非 FAQ、花钱、删数据、操作生产系统、改知识库 Wiki 正文 —— 都要主人说“可以”。

## 模型

谁用什么模型、备用顺序，看 `models.json`，或在“团队进度”面板里改。

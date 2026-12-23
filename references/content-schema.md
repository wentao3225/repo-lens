# `content.json` 写作规范

`collect_repo.py` 负责事实，`content.json` 负责中文解读，`render_report.py` 把两者合成 HTML。
本文件是 `content.json` 的字段契约；渲染前会严格校验，缺字段或超范围会直接报错并列出路径。

> 通用约定
> - 所有文本都是**纯文本**：不要写 Markdown（`**`、`#`、反引号、`[链接](url)`）或 HTML 标签，渲染器会原样转义。
> - 段落之间用空行 `\n\n` 分隔；需要换行时用单个 `\n`。
> - 星标、Fork、许可证、版本号、贡献者占比等**只从 `data.json` 抄**，不要凭记忆填写。
> - `data.json` 里没有的事实，要么不写，要么明确标注「据 README / 据目录结构推断 / 选型参考」。
> - 不要把 README 里的营销数字（如“开发效率提升 200%”）当作独立结论；引用时注明「项目方表述」。
> - 数组顺序就是页面展示顺序；建议按重要性从高到低排列。

## 顶层字段

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `schema_version` | int | 是 | 固定为 `1` |
| `tagline` | string | 是 | 8–90 字，一句话定位；显示在首屏大标题下方，要具体，不要口号 |
| `verdict` | object | 是 | 编辑结论，见下 |
| `what_is_it` | object | 是 | 项目作用 |
| `tech_stack` | object | 是 | 语言与技术栈 |
| `difficulty` | object | 是 | 使用门槛 |
| `audience` | object | 是 | 适合人群 |
| `highlights` | array | 是 | 核心亮点，≥3 项 |
| `health` | object | 是 | 维护与社区健康度 |
| `risks` | array | 是 | 风险与注意事项，≥2 项 |
| `alternatives` | array | 是 | 同类项目对比，≥1 项（建议 3 项） |
| `learning_path` | array | 是 | 上手与进阶路径，≥2 阶段（建议 3–4 阶段） |
| `scores` | array | 是 | 编辑评分，≥4 项（建议 5 项） |
| `conclusion` | string | 是 | 40–1000 字，总结与建议 |
| `sources` | array | 否 | 额外来源 `[{label, url}]`，url 必须是 http(s) |

## `verdict`

```json
{
  "score": 4.7,
  "label": "强烈推荐上手",
  "best_for": "需要快速交付、文档清晰且类型友好的 Python API 的开发者与团队",
  "summary": "两段以内的执行摘要，先给结论再给理由。\n\n第二段可以补充适用前提或提醒。",
  "try_if": ["……", "……"],
  "skip_if": ["……", "……"]
}
```

- `score`：0–5 的数字，允许一位小数；这是编辑综合评分，与 `scores` 保持同一量级。
- `label`：2–16 字，如「值得上手」「强烈推荐」「谨慎选择」「不建议」。
- `best_for`：6–120 字，一句话说清最适合谁/什么场景，显示在首屏和总结。
- `summary`：40–600 字，2–3 段，核心结论 + 关键依据。
- `try_if`：≥2 条，具体到场景或目标，避免「想学习新技术」这类空话。
- `skip_if`：≥1 条（建议 2–3 条），反面筛选条件，帮助读者快速排除。

## `what_is_it`（项目作用）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `elevator_pitch` | string | 是 | 60–1200 字，2–3 段：它是什么、给谁用、核心价值；第一段就要让非本项目用户听懂 |
| `problem` | string | 是 | 20–600 字：它解决什么真实问题/痛点，没有它会怎样 |
| `core_capabilities` | array | 是 | ≥3 项 `{title(2–40), detail(15–400)}`：核心能力，每项说清「能做什么 + 意味着什么」 |
| `how_it_works` | array | 是 | ≥2 项 `{title(2–50), detail(15–500)}`：工作流程，按使用顺序排列 |
| `use_cases` | array | 是 | ≥2 项 `{scenario(2–50), detail(15–400)}`：典型场景，建议 3 个，含一个非显而易见的场景 |
| `not_for` | array | 是 | ≥1 条（建议 2–3 条）字符串：不适合的场景/需求 |

## `tech_stack`（语言与技术栈）

> 语言占比条由渲染器从 `data.json` 自动生成，这里只写解读。

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `overview` | string | 是 | 40–1200 字：整体技术路线，主语言为什么合适，哪些是核心、哪些只是辅助 |
| `categories` | array | 是 | ≥2 项（建议 3–4 项）`{category(2–30), items([string]≥1), note(可选,≤300)}`，如「核心运行时」「前端框架」「数据与存储」「工程化」 |
| `architecture` | string | 是 | 30–1200 字：代码/模块如何组织、请求或数据如何流动，可点出 monorepo/分层/插件机制等 |
| `dependencies` | array | 是 | 0–8 项 `{name, role(2–200), evidence(可选,≤120)}`：只列真正关键的依赖，`evidence` 写 `pyproject.toml` / `package.json` 等出处 |
| `tooling` | array | 是 | 字符串数组（可为空）：构建、测试、CI、部署工具 |
| `notes` | string | 否 | ≤400 字：技术栈相关的补充/不确定说明 |

写法要求：
- 只写 `manifests`、文件树、README 能支撑的内容；看不到证据的推断加「从目录结构推断」。
- 不要把所有依赖抄一遍，挑 3–6 个对理解项目有帮助的。
- 区分「仓库自身开发用的工具」和「使用者需要安装的运行时依赖」。

## `difficulty`（使用门槛）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `level` | int | 是 | 1–5 的整数，1 最低、5 最高 |
| `label` | string | 是 | 2–16 字，如「低门槛」「较低门槛」「中等门槛」「较高门槛」「硬核」 |
| `summary` | string | 是 | 20–600 字：为什么是这个等级，门槛主要卡在哪 |
| `dimensions` | array | 是 | ≥3 项（建议 4 项）`{name(2–30), score(1–5), note(4–220)}`；**1 = 轻松，5 = 很吃力**，如环境准备、语言基础、概念理解、部署运维 |
| `prerequisites` | array | 是 | ≥2 条（建议 3–4 条）字符串：动手前要会/要装的东西，具体到版本或知识点 |
| `time_to_first_result` | string | 是 | 2–30 字，如「约 10–20 分钟」「约 1–2 小时」「约 1 天」 |
| `quick_start` | array | 是 | ≥1 项（建议 3–4 步）`{step(2–80), command(可选,≤1200), note(可选,≤400)}`；`command` 与 `note` 至少填一项 |
| `pitfalls` | array | 是 | ≥1 条（建议 2–4 条）字符串：新手最容易踩的坑 |

写法要求：
- `quick_start` 的步骤和命令必须能在 README / 清单文件里找到依据；README 没写就明确说「README 未提供官方快速开始，以下为通用探索路径」，不要编造脚本名、端口或参数。
- `command` 只放要执行的命令/代码，不要放 `$ ` 提示符；步骤标题和解释写在 `step` / `note`。
- 示例代码较长时可以直接放 `command`，渲染器会放进可复制的代码块。

## `audience`（适合人群）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `summary` | string | 是 | 20–600 字：总体判断，谁最该看、谁可以略过 |
| `personas` | array | 是 | ≥2 项（建议 3–4 项）`{name(2–40), fit, reason(15–400)}`；`fit` 只能是 `强烈推荐` / `适合` / `谨慎` / `不适合` |
| `not_suitable` | array | 是 | ≥1 项（建议 2–3 项）`{name(2–40), reason(10–300)}`：可能不适合的人群及原因 |

写法要求：
- 人群要具体到角色 + 阶段，如「需要把模型封装成 HTTP 服务的算法工程师」，不要只写「开发者」。
- `personas` 与 `not_suitable` 不要重复；`not_suitable` 用「角色：原因」的结构写原因。

## `highlights`（核心亮点）

数组，≥3 项（建议 4–5 项），每项：

```json
{
  "title": "亮点标题（2–40 字）",
  "detail": "具体说明它强在哪、对使用者意味着什么（15–400 字）",
  "evidence": "README 的 Features 段落 / package.json / 语言占比 / 最近 Release 等"
}
```

`evidence` 必填，写清依据来源；没有依据的「亮点」不要写。

## `health`（维护与社区健康度）

```json
{
  "status": "高度活跃",
  "tone": "good",
  "summary": "结合最近提交、Release、Issue、贡献者数据给出判断（20–700 字）。",
  "signals": [
    {"label": "提交频率", "value": "近 30 天 100+ 条（样本）", "tone": "good"},
    {"label": "最新版本", "value": "0.168.4 · 2026-12-21", "tone": "good"},
    {"label": "Issue 处理", "value": "99.9% 已关闭", "tone": "good"}
  ]
}
```

- `status`：2–16 字，如「高度活跃」「稳定维护」「节奏放缓」「接近停滞」「已归档」。必须由数据支撑，不要因为 star 多就写活跃。
- `tone`：可选，`good`（绿）/ `neutral`（蓝）/ `warn`（黄），默认 `good`。
- `signals`：≥3 项（建议 4–6 项），`tone` 只能是 `good` / `neutral` / `warn`；`value` 尽量带数字。
- 提交数据只是最近 100 条样本（`capped_at_100=true` 时表示实际可能更多），措辞要保留这个限定。
- 贡献者数据是前 30 位样本的占比，注意识别 `[bot]` 账号，不要把机器人当成真人维护者。
- Issue 开/关数量来自 GitHub 搜索（不含 PR）；「已关闭比例高」不等于问题都解决了。

渲染器会自动生成：提交/Issue/贡献者/Release 数据面板、社区档案清单、语言占比条，不需要在 `content.json` 里重复罗列原始数字。

## `risks`（风险与注意事项）

数组，≥2 项（建议 3–4 项），每项 `{title(2–50), detail(15–500), severity}`；`severity` 只能是 `高` / `中` / `低`。

可考虑的角度：维护者集中度/bus factor、版本迭代与破坏性变更、许可证与合规、安全面、部署运维成本、文档与生态成熟度、项目定位局限、归档/停更信号。只写有依据的风险，并给出可操作的应对建议。

## `alternatives`（同类项目对比）

数组，≥1 项（建议 3 项），每项：

```json
{
  "name": "Flask",
  "url": "https://github.com/pallets/flask",
  "positioning": "一句话定位（4–120 字）",
  "difference": "与当前项目的关键差异（10–400 字）",
  "when_to_choose": "什么情况下选它而不是当前项目（8–300 字）"
}
```

- 这是**选型参考**，不是严格 benchmark；拿不准的差异不要写死。
- `url` 可留空字符串，但推荐填官方 GitHub 仓库地址。

## `learning_path`（上手与进阶路径）

数组，≥2 阶段（建议 4 阶段），每项 `{stage(2–30), goal(4–100), actions([string]≥1)}`。

- `stage` 如「阶段 0 · 前置基础」「第 1 周 · 跑通最小示例」；`goal` 是这一阶段要达成的结果；`actions` 是 2–4 条可执行动作。
- 至少有一条行动建议直接指向仓库里的文档/示例/目录，而不是泛泛的「多练习」。

## `scores`（编辑评分）

数组，≥4 项（建议 5 项），每项 `{name(2–30), score(0–5), note(4–220)}`。

- 建议维度：实用价值、上手友好、文档与示例、维护活跃度、社区与生态；可按项目类型调整。
- `note` 必须给打分的理由，不要只写「很好」「一般」。
- 评分是编辑判断，不是 GitHub 官方数据。

## `conclusion`

40–1000 字，2 段以内：重申综合建议、最适合谁、开始的第一步；语气克制，不要重复全文。

## `sources`

可选，`[{label, url}]`。仓库链接会自动加入，这里补充官网文档、Release 页、PyPI/npm 页等关键来源。

## 完整示例

见 `examples/report_content.example.json`（以 FastAPI 为例，需配合 `fastapi/fastapi` 的采集数据使用）。

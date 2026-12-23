---
name: repo-lens
description: |
  RepoLens（仓库透镜）：给定 GitHub 仓库链接、owner/repo 或项目名，自动采集公开数据，
  产出一份详细、离线可读的中文 HTML 项目洞察报告，覆盖项目基本信息、作用、语言与技术栈、
  使用门槛、适合人群，以及核心亮点、社区健康度、风险、同类对比、上手路径和编辑评分。
  触发词：分析这个 GitHub 项目、看看这个仓库怎么样、这个开源项目值不值得用、评估这个 repo、
  做一份项目调研报告、repo-lens、仓库透镜、帮我拆解这个仓库、选型对比某个开源项目。
  适用于评估任意公开 GitHub 仓库；不用于私有仓库抓取、代码安全审计或压测。
agent_created: true
---

# RepoLens · 仓库透镜

把任意公开 GitHub 仓库拆成一份「看得懂、有依据、能拿去选型和上手」的中文 HTML 报告。

流程固定为四段：**采集证据 → 读数据 → 写编辑内容 → 渲染并交付**。
`collect_repo.py` 只负责事实，`content.json` 负责中文解读，`render_report.py` 负责校验与成片。

## 路径与依赖

- `<SKILL_DIR>`：本文件所在目录。脚本与资源均用它内部定位，不需要硬编码绝对路径。
- `<TARGET>`：用户给出的 GitHub URL、`owner/repo`，或项目名。
- 运行环境：**Python 3.11+**（采集脚本用到标准库 `tomllib`），**不依赖任何第三方包**。
- 输出目录：`<SKILL_DIR>/reports/`，已被 `.gitignore` 忽略；每次生成的报告都放这里。
- 中间数据：`<SKILL_DIR>/.cache/work/<owner>-<repo>/`，包含 `data.json`、`README.snapshot.md` 和编辑写的 `content.json`，整个 `.cache/` 已被忽略。
- 凭据：采集脚本会读取 `<SKILL_DIR>/.env`（不覆盖已有环境变量），再按
  `GITHUB_TOKEN` → `GH_TOKEN` → `gh auth token` → 匿名的顺序取 token。
  本机已登录 `gh` 时通常无需额外配置；匿名访问容易触发 60 次/小时的限流。

```bash
# 所有命令都在 <SKILL_DIR> 下执行
cd "<SKILL_DIR>"
```

> Windows Git Bash 下若终端中文/emoji 显示异常，可在命令前加 `PYTHONIOENCODING=utf-8`；
> 两个脚本已自行把标准输出切到 UTF-8，一般不需要额外处理。

## 第一步：理解输入

支持三种形式，脚本会自动识别：

| 输入 | 例子 |
| --- | --- |
| GitHub 链接 | `https://github.com/fastapi/fastapi`、`github.com/fastapi/fastapi/tree/master/docs`、`git@github.com:fastapi/fastapi.git` |
| `owner/repo` | `fastapi/fastapi` |
| 项目名 | `fastapi`、`FastAPI framework`、`uv` |

- 一次只生成一个仓库的报告；用户一次给了多个仓库时，逐个执行，或先问清优先级。
- 用户没有指定仓库时，不要追问参数细节，先按最自然的理解执行。
- 输入是项目名时，脚本会在 GitHub 搜索，并按「名称精确度 + 星标」自动选择最匹配的仓库。

## 第二步：采集数据

```bash
python scripts/collect_repo.py "<TARGET>"
```

常用参数（按需追加，不要无脑全加）：

- `--refresh`：忽略 30 分钟内的 API 缓存，用户明确要看「最新」数据时使用。
- `--proxy http://127.0.0.1:7890`：显式代理；脚本默认也会读取 `HTTPS_PROXY` / `HTTP_PROXY`。
- `--no-auth`：强制匿名访问（一般不用，容易限流）。
- `--out <path>`：自定义 `data.json` 路径（连带决定工作目录，一般不用）。
- `--json`：把完整数据打印到 stdout（需要程序化读取时用，通常直接读文件即可）。

脚本成功后会打印摘要，重点关注四行：

1. **选中仓库**与 `selection.confidence`（`high` / `medium` / `low`）；
2. **数据文件**路径与 **README 快照**路径；
3. **警告**（例如部分接口失败、README 太大被截断、文件树被截断）；
4. 认证方式与剩余限流。

### 置信度与候选处理

- `high` / `medium`：直接继续。
- `low`：脚本已经按最匹配的仓库继续采集，并在 `data.json` 的 `selection.candidates` 里保留候选。
  此时**不要悄悄换仓库**；照常生成报告（报告「项目基本信息」会自动显示名称匹配说明和候选列表），
  同时在最终回复里明确说明「按项目名匹配到 X，置信度低」并列出 2–3 个候选，请用户确认是否换一个。
  如果用户点名的是某个明显不同的项目，先和用户确认再继续。

### 采集失败时

| 现象 | 处理 |
| --- | --- |
| 提示限流 / 403 | 确认 `gh auth token` 可用，或让用户设置 `GITHUB_TOKEN`；再不行加 `--refresh` 重试或稍后再试 |
| 网络超时 / 连接失败 | 检查代理，追加 `--proxy <url>`，或把代理写进 `<SKILL_DIR>/.env` |
| 仓库不存在 / 搜不到 | 把脚本报错原样告诉用户，请其核对链接或 `owner/repo` |
| `tomllib` 缺失 | Python 版本低于 3.11，提示用户升级解释器 |
| 有 `warnings` | 不阻塞流程；必须在报告的「数据说明」和最终回复里点出受影响的部分，不要编造缺失数据 |

## 第三步：读数据与写 `content.json`

先读这两份文件（通常位于 `.cache/work/<owner>-<repo>/`）：

- `data.json`：全部事实数据。字段很多，可先用下面命令快速看骨架，再按需查看具体字段：

```bash
python - <<'PY'
import json
d = json.load(open(".cache/work/<owner>-<repo>/data.json", encoding="utf-8"))
print("repo:", {k: d["repo"].get(k) for k in ("full_name", "description", "language", "license", "stars", "forks", "created_at", "pushed_at", "archived", "topics")})
print("selection:", d["selection"]["method"], d["selection"]["confidence"], d["selection"]["note"])
print("languages:", d["languages"][:6])
print("manifests:", [(m["path"], m["kind"]) for m in d["manifests"]])
print("releases:", [(r.get("tag"), r.get("published_at")) for r in d["releases"][:5]])
print("contributors:", [(c.get("login"), c.get("share")) for c in d["contributors"][:8]])
print("stats:", d["stats"])
print("community_files:", d["community_files"])
print("community health:", d.get("community"))
print("tree:", {k: d["tree"].get(k) for k in ("ci_workflows", "infra_files", "truncated")}, "top_level:", d["top_level"][:20])
print("warnings:", d.get("warnings"))
PY
```

- `README.snapshot.md`：README 全文快照（最长 60,000 字符，注意 `readme.truncated`）。项目定位、
  特性列表、安装/快速开始命令、版本要求基本都在这里；**快速开始命令必须能在这份快照或清单文件里找到出处**。

然后按 `<SKILL_DIR>/references/content-schema.md` 写一份 `content.json`，保存到工作目录：

```
<SKILL_DIR>/.cache/work/<owner>-<repo>/content.json
```

完整示例见 `<SKILL_DIR>/examples/report_content.example.json`（基于 `fastapi/fastapi` 的真实采集数据）。

### 写作红线

1. **事实只用数据里的**：星标、Fork、许可证、版本号、提交数、贡献者占比、依赖名，全部抄自
   `data.json` 或 README 快照；不要用记忆补全版本号或指标。
2. **区分事实、推断与编辑判断**：看不到证据的推断要写明「据 README / 据目录结构推断 / 选型参考」；
   README 里的营销数字（如「性能提升 300%」）引用时注明「项目方表述」。
3. **纯文本**：`content.json` 不支持 Markdown 或 HTML，不要写 `**加粗**`、反引号、`#` 标题、`[文字](url)`；
   命令和代码直接放进 `command` 字段。段落之间用 `\n\n`，段内换行用 `\n`。
4. **具体、可读、有取舍**：避免「功能强大、生态丰富」这类空话；每条亮点必须给 `evidence`，
   每条风险必须给应对建议，每个评分必须给理由，人群要具体到角色 + 阶段。
5. **诚实边界**：你没有安装、运行、审计这个项目；不要声称做过压测、安全审计或实际部署。
   报告末尾的「数据说明」会自动写明这一点。
6. **数据口径**：提交统计只是默认分支最近 100 条样本（`capped_at_100` 表示实际可能更多）；
   贡献者占比是前 30 位样本内的占比，注意识别 `[bot]` 账号；Issue 开/关数量不含 PR；
   「已关闭比例高」不等于问题都已解决。
7. **替代项目是选型参考**：写关键差异和适用场景即可，拿不准的差异不要写死。

如果 `highlights`、`risks`、`alternatives`、`scores` 等板块需要写当前仓库之外的知识（例如同类项目），
可以直接写通用选型认知，但要在措辞上保持「参考」口吻，不要伪造对方仓库的具体数字。

## 第四步：校验并渲染报告

```bash
python scripts/render_report.py \
  --data .cache/work/<owner>-<repo>/data.json \
  --content .cache/work/<owner>-<repo>/content.json
```

- 默认输出：`reports/<owner>-<repo>-<YYYYMMDD-HHmm>.html`（重名会自动加 `-2`、`-3`）。
- 用户要求生成后直接打开浏览器时，追加 `--open`（或用自己的浏览器工具打开）；不要默认弹窗。
- 需要指定文件名时用 `--out reports/<自定义名>.html`，但始终放在 `reports/` 下。

校验失败时，脚本会列出每个错误路径（如 `verdict.summary：太短（至少 40 个字符，当前 12）`）。
逐条修正 `content.json` 后重新运行，直到成功。**不要绕过校验或手改生成的 HTML**。

渲染成功会打印：

```
RepoLens 报告已生成
  文件：<绝对路径>
  大小：… KB；渲染于 …
  内容：14 个板块（含速览）、N 项评分、M 条风险提示
  自检：单文件自包含，无外部脚本/样式/字体依赖；正文非空白字符约 …
```

## 第五步：交付

向用户汇报时保持简短，包含：

1. **报告位置**：渲染日志里的绝对路径（Markdown 链接或反引号均可），可补充文件大小。
2. **一句话结论**：综合评分 + 标签 + 最适合谁（来自 `verdict`）。
3. **关键提醒**：1–2 条最需要注意的风险或数据边界（如置信度低、README 被截断、提交样本封顶）。
4. 若 `confidence == "low"`：列出候选 `full_name` 与星标，请用户确认是否重新生成。

不要把整篇报告贴进对话，也不要重复罗列全部章节；报告本身就是交付物。

## 报告结构（13 个编号板块 + 速览）

1. 执行摘要
2. 项目基本信息
3. 项目作用
4. 语言与技术栈
5. 使用门槛
6. 适合人群
7. 核心亮点
8. 维护与社区健康度
9. 风险与注意事项
10. 同类项目对比
11. 上手与进阶路径
12. 编辑评分
13. 总结与数据说明

渲染器还会自动生成：首屏速览（评分环、统计条）、粘性目录、语言占比条、健康度数据面板
（提交 / Issue / 贡献者 / Release）、社区档案清单、数据来源与边界说明。
报告是单文件自包含 HTML，支持深浅色主题、移动端、打印 / 导出 PDF，不依赖任何外部资源。

## 目录速查

```
repo-lens/
├── SKILL.md                     # 本文件：工作流
├── README.md                    # 给人看的使用说明
├── references/content-schema.md # content.json 字段契约与写作规范
├── examples/report_content.example.json
├── scripts/
│   ├── collect_repo.py          # 采集 GitHub 公开数据 → data.json + README 快照
│   └── render_report.py         # 校验 content.json + 渲染 HTML
├── templates/report.html        # HTML 骨架
├── assets/style.css             # 编辑部技术档案风样式（含深浅色 / 打印 / 响应式）
├── assets/app.js                # 主题切换、目录高亮、复制命令等交互
├── tests/test_repolens.py       # 标准库 unittest 单测
├── reports/                     # 报告输出（git 忽略）
└── .cache/                      # API 缓存、工作目录、content.json（git 忽略）
```

## 维护自检

改动脚本、模板、样式或校验规则后，运行：

```bash
python -m py_compile scripts/collect_repo.py scripts/render_report.py
python -m unittest discover -s tests -v
```

并用 `examples/report_content.example.json` 配合 `fastapi/fastapi` 的采集数据重新渲染一份报告做人工检查。

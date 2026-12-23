# RepoLens · 仓库透镜

给一个 GitHub 链接、`owner/repo` 或项目名，生成一份详细的中文 HTML 项目洞察报告。

报告覆盖 13 个板块：执行摘要、项目基本信息、项目作用、语言与技术栈、使用门槛、适合人群、
核心亮点、维护与社区健康度、风险与注意事项、同类项目对比、上手与进阶路径、编辑评分、总结与数据说明。
成片是**单文件自包含 HTML**，支持深浅色主题、移动端、打印 / 导出 PDF，不依赖任何外部脚本、样式、字体或图片。

## 工作方式

```
输入 (URL / owner/repo / 项目名)
        │
        ▼
scripts/collect_repo.py ──► .cache/work/<owner>-<repo>/data.json + README.snapshot.md
        │                          （GitHub REST API 公开数据 + README 快照 + 依赖清单解析）
        ▼
编辑（LLM）按 references/content-schema.md 写 content.json
        │
        ▼
scripts/render_report.py ──► reports/<owner>-<repo>-<YYYYMMDD-HHmm>.html
```

- **采集脚本只使用 Python 标准库**，要求 Python 3.11+（用到 `tomllib`）。
- **事实与解读分离**：数字、版本、许可证、依赖、贡献者、Release 都来自采集数据；
  评分、门槛、人群、亮点、风险等由编辑基于证据撰写，并在报告里标明是编辑判断。
- **数据新鲜度**：API 响应默认缓存 30 分钟，`--refresh` 可强制刷新；报告会标注数据快照时间。

## 快速开始

在 skill 目录下执行：

```bash
# 1. 采集（三种输入都支持）
python scripts/collect_repo.py https://github.com/fastapi/fastapi
python scripts/collect_repo.py fastapi/fastapi
python scripts/collect_repo.py fastapi

# 2. 写 content.json（由 Agent 完成），保存到工作目录
#    .cache/work/fastapi-fastapi/content.json

# 3. 校验并渲染
python scripts/render_report.py \
  --data .cache/work/fastapi-fastapi/data.json \
  --content .cache/work/fastapi-fastapi/content.json
```

渲染成功后会输出报告绝对路径，默认保存到 `reports/<owner>-<repo>-<时间戳>.html`。

直接用示例内容试跑（配合已采集的 `fastapi/fastapi` 数据）：

```bash
python scripts/render_report.py \
  --data .cache/work/fastapi-fastapi/data.json \
  --content examples/report_content.example.json
```

## 在 Agent 中使用

对 Agent 说类似的话即可触发：

- 「分析一下 https://github.com/owner/repo，出一份中文报告」
- 「这个开源项目值不值得用：owner/repo」
- 「帮我调研一下 XXX 这个项目，看看门槛、适合人群和替代方案」
- 「/repo-lens owner/repo」

完整工作流、置信度处理和交付规范见 [`SKILL.md`](SKILL.md)；
`content.json` 的字段、长度限制、枚举值和写作要求见 [`references/content-schema.md`](references/content-schema.md)。

## 输入与匹配规则

| 输入类型 | 示例 | 行为 |
| --- | --- | --- |
| GitHub URL | `https://github.com/owner/repo`、`github.com/owner/repo/tree/main/docs`、`git@github.com:owner/repo.git` | 直接定位，`confidence = high` |
| `owner/repo` | `owner/repo` | 直接定位，`confidence = high` |
| 项目名 | `fastapi` | GitHub 搜索后按名称精确度与星标排序匹配 |

项目名匹配的置信度：

- `high`：精确同名且星标明显领先，或 `owner/repo` 完全一致；
- `medium`：精确同名但有接近的竞争者，或非精确但相关度和星标明显领先；
- `low`：没有精确同名命中，或候选之间难以区分。此时报告会自动显示候选列表和匹配说明，
  Agent 也会在回复里提示用户确认。

## 配置

复制 `.env.example` 为 `.env`（已被 git 忽略），按需填写：

```dotenv
GITHUB_TOKEN=ghp_xxx
# HTTPS_PROXY=http://127.0.0.1:7890
```

- Token 读取顺序：`GITHUB_TOKEN` → `GH_TOKEN` → `gh auth token` → 匿名。
  已登录 GitHub CLI（`gh auth login`）时无需再配 token。
- 匿名访问 GitHub API 限额很低（约 60 次/小时），采集一个仓库通常需要十几次请求，建议配置 token。
- 代理也可以通过 `--proxy http://127.0.0.1:7890` 显式传入，或直接使用环境变量 `HTTPS_PROXY` / `HTTP_PROXY`。
- `.env` 中的值不会覆盖已存在的环境变量。

### 采集脚本参数

| 参数 | 说明 |
| --- | --- |
| `--refresh` | 忽略本地 API 缓存，强制重新请求 |
| `--cache-ttl <秒>` | API 缓存有效期，默认 `1800` |
| `--timeout <秒>` | 单次 HTTP 超时，默认 `30` |
| `--proxy <url>` | 显式 HTTP(S) 代理 |
| `--no-auth` | 不使用任何 token（匿名） |
| `--api-base <url>` | GitHub API 地址，默认 `https://api.github.com`，也可用 `GITHUB_API_URL` |
| `--out <path>` | 自定义 `data.json` 路径 |
| `--json` | 将完整采集结果打印到 stdout |

### 渲染脚本参数

| 参数 | 说明 |
| --- | --- |
| `--data <path>` | 必填，`collect_repo.py` 产出的 `data.json` |
| `--content <path>` | 必填，按 schema 编写的中文 `content.json` |
| `--out <path>` | 可选，自定义输出 HTML 路径；默认 `reports/<owner>-<repo>-<YYYYMMDD-HHmm>.html` |
| `--open` | 渲染后用默认浏览器打开报告 |

## 报告长什么样

- **视觉**：编辑部技术档案风——纸张米色、深绿主色、信号橙强调、衬线大标题、深色首屏速览区。
- **首屏**：仓库名、一句话定位、编辑结论、综合评分环、关键统计条（星标 / Fork / 贡献者 / Issue / 年龄 / 最近推送 / 最新版本 / 协议）。
- **正文**：13 个编号板块 + 粘性目录 + 阅读进度条。
- **数据面板**：语言占比条、提交活跃度、Issue 处理、贡献者集中度、最近版本、社区档案清单。
- **交互**：深浅色主题切换（记忆偏好）、目录滚动高亮、一键复制命令、回到顶部、打印 / PDF 样式。
- **移动端**：单列布局、可折叠目录、表格横向滚动。
- **离线**：CSS、JS、SVG 图标全部内联，无网络请求。

## 目录结构

```
repo-lens/
├── SKILL.md                      # Agent 工作流与交付规范
├── README.md                     # 本文件
├── LICENSE                       # MIT
├── .env.example                  # token / 代理配置示例
├── .gitignore                    # 忽略 reports/、.cache/、.env 等
├── references/
│   └── content-schema.md         # content.json 字段契约与写作规范
├── examples/
│   └── report_content.example.json
├── scripts/
│   ├── collect_repo.py           # 采集脚本（仅标准库）
│   └── render_report.py          # 校验 + 渲染脚本（仅标准库）
├── templates/report.html
├── assets/style.css
├── assets/app.js
├── tests/test_repolens.py
├── reports/                      # 生成的报告（git 忽略）
└── .cache/                       # API 缓存与工作目录（git 忽略）
```

## 开发与测试

```bash
python -m py_compile scripts/collect_repo.py scripts/render_report.py
python -m unittest discover -s tests -v
```

单元测试覆盖：输入解析、项目名候选匹配与置信度、多种依赖清单解析、`content.json` 校验、
13 个板块的离线渲染、空数据降级、HTML 转义与非法链接过滤、默认输出路径、`.env` 读取。

## 已知边界

- 只采集**公开** GitHub 仓库；私有仓库需要额外授权，不在本 skill 范围内。
- 不安装、不运行、不审计目标代码；评分与结论是编辑判断，不是官方数据或安全审计。
- 提交统计只基于默认分支最近 100 条样本，贡献者占比基于前 30 位样本；报告会明确标注口径。
- 文件树很大时可能被 GitHub API 截断，依赖清单与社区文件识别可能不完整，`warnings` 和报告末尾会提示。
- README 最长采集 60,000 字符，超出部分会被截断。
- 同类项目对比来自公开生态认知，是选型参考而非严格 benchmark。

## License

[MIT](LICENSE)

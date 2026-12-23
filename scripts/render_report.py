#!/usr/bin/env python3
"""RepoLens report renderer.

Merges a collected ``data.json`` with an editor-written ``content.json`` into a
single self-contained HTML report and saves it under ``<skill>/reports/``.

Usage:
    python render_report.py --data data.json --content content.json \
        [--out reports/owner-repo-20261223-1130.html] [--open]
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = SKILL_DIR / "templates" / "report.html"
CSS_PATH = SKILL_DIR / "assets" / "style.css"
JS_PATH = SKILL_DIR / "assets" / "app.js"
DEFAULT_REPORT_DIR = SKILL_DIR / "reports"

FIT_CLASSES = {"强烈推荐": "fit-strong", "适合": "fit-good", "谨慎": "fit-caution", "不适合": "fit-avoid"}
TONES = ("good", "neutral", "warn")
SEVERITIES = ("高", "中", "低")
SEVERITY_CLASS = {"高": "sev-high", "中": "sev-medium", "低": "sev-low"}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

class ContentError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("content.json validation failed")
        self.errors = errors


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class _Check:
    def __init__(self) -> None:
        self.errors: list[str] = []

    def fail(self, path: str, message: str) -> None:
        self.errors.append(f"{path}：{message}")

    def obj(self, parent: dict[str, Any], key: str, path: str) -> dict[str, Any]:
        value = parent.get(key)
        if not isinstance(value, dict):
            self.fail(f"{path}.{key}", "缺失，或不是对象")
            return {}
        return value

    def text(self, parent: dict[str, Any], key: str, path: str, min_len: int = 1, max_len: int | None = None) -> str:
        value = parent.get(key)
        full = f"{path}.{key}"
        if not isinstance(value, str) or not value.strip():
            self.fail(full, "缺失或为空字符串")
            return ""
        value = value.strip()
        if len(value) < min_len:
            self.fail(full, f"太短（至少 {min_len} 个字符，当前 {len(value)}）")
        if max_len is not None and len(value) > max_len:
            self.fail(full, f"太长（最多 {max_len} 个字符，当前 {len(value)}）")
        return value

    def opt_text(self, parent: dict[str, Any], key: str, path: str, max_len: int | None = None) -> str:
        value = parent.get(key)
        if value is None:
            return ""
        if not isinstance(value, str):
            self.fail(f"{path}.{key}", "必须是字符串")
            return ""
        value = value.strip()
        if max_len is not None and len(value) > max_len:
            self.fail(f"{path}.{key}", f"太长（最多 {max_len} 个字符）")
        return value

    def items(self, parent: dict[str, Any], key: str, path: str, min_items: int = 1,
              allow_empty: bool = False) -> list[Any]:
        value = parent.get(key)
        full = f"{path}.{key}"
        if not isinstance(value, list):
            self.fail(full, "缺失，或不是数组")
            return []
        if not allow_empty and len(value) < min_items:
            self.fail(full, f"至少需要 {min_items} 项（当前 {len(value)} 项）")
        return value

    def str_list(self, parent: dict[str, Any], key: str, path: str, min_items: int = 1,
                 allow_empty: bool = False) -> list[str]:
        arr = self.items(parent, key, path, min_items, allow_empty)
        out: list[str] = []
        for i, item in enumerate(arr):
            if not isinstance(item, str) or not item.strip():
                self.fail(f"{path}.{key}[{i}]", "必须是非空字符串")
            else:
                out.append(item.strip())
        return out

    def obj_list(self, parent: dict[str, Any], key: str, path: str, min_items: int = 1,
                 allow_empty: bool = False) -> list[tuple[dict[str, Any], str]]:
        arr = self.items(parent, key, path, min_items, allow_empty)
        out: list[tuple[dict[str, Any], str]] = []
        for i, item in enumerate(arr):
            full = f"{path}.{key}[{i}]"
            if not isinstance(item, dict):
                self.fail(full, "必须是对象")
                continue
            out.append((item, full))
        return out

    def score(self, parent: dict[str, Any], key: str, path: str, lo: float = 0, hi: float = 5,
              allow_zero: bool = True) -> None:
        value = parent.get(key)
        if not _is_num(value):
            self.fail(f"{path}.{key}", f"必须是数字（{lo:g}–{hi:g}）")
        elif value < lo or value > hi or (not allow_zero and value == 0):
            self.fail(f"{path}.{key}", f"超出范围（允许 {lo:g}–{hi:g}，当前 {value}）")

    def choice(self, parent: dict[str, Any], key: str, path: str, options: tuple[str, ...], optional: bool = False) -> None:
        value = parent.get(key)
        if optional and (value is None or value == ""):
            return
        if value not in options:
            self.fail(f"{path}.{key}", f"必须是 {' / '.join(options)} 之一（当前 {value!r}）")


def validate_content(content: Any) -> list[str]:
    """Validate the narrative content. Returns a list of readable errors."""
    c = _Check()
    if not isinstance(content, dict):
        return ["顶层：content.json 必须是一个 JSON 对象"]
    if content.get("schema_version") != 1:
        c.fail("schema_version", "必须为 1")
    c.text(content, "tagline", "", 8, 90)

    # verdict
    v = c.obj(content, "verdict", "")
    c.score(v, "score", "verdict", 0, 5)
    c.text(v, "label", "verdict", 2, 16)
    c.text(v, "best_for", "verdict", 6, 120)
    c.text(v, "summary", "verdict", 40, 600)
    c.str_list(v, "try_if", "verdict", 2)
    c.str_list(v, "skip_if", "verdict", 1)

    # what_is_it
    w = c.obj(content, "what_is_it", "")
    c.text(w, "elevator_pitch", "what_is_it", 60, 1200)
    c.text(w, "problem", "what_is_it", 20, 600)
    for item, path in c.obj_list(w, "core_capabilities", "what_is_it", 3):
        c.text(item, "title", path, 2, 40)
        c.text(item, "detail", path, 15, 400)
    for item, path in c.obj_list(w, "how_it_works", "what_is_it", 2):
        c.text(item, "title", path, 2, 50)
        c.text(item, "detail", path, 15, 500)
    for item, path in c.obj_list(w, "use_cases", "what_is_it", 2):
        c.text(item, "scenario", path, 2, 50)
        c.text(item, "detail", path, 15, 400)
    c.str_list(w, "not_for", "what_is_it", 1)

    # tech_stack
    t = c.obj(content, "tech_stack", "")
    c.text(t, "overview", "tech_stack", 40, 1200)
    for item, path in c.obj_list(t, "categories", "tech_stack", 2):
        c.text(item, "category", path, 2, 30)
        c.str_list(item, "items", path, 1)
        c.opt_text(item, "note", path, 300)
    c.text(t, "architecture", "tech_stack", 30, 1200)
    for item, path in c.obj_list(t, "dependencies", "tech_stack", 0, allow_empty=True):
        c.text(item, "name", path, 1, 80)
        c.text(item, "role", path, 2, 200)
        c.opt_text(item, "evidence", path, 120)
    c.str_list(t, "tooling", "tech_stack", 0, allow_empty=True)
    c.opt_text(t, "notes", "tech_stack", 400)

    # difficulty
    d = c.obj(content, "difficulty", "")
    level = d.get("level")
    if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= 5:
        c.fail("difficulty.level", "必须是 1–5 的整数")
    c.text(d, "label", "difficulty", 2, 16)
    c.text(d, "summary", "difficulty", 20, 600)
    for item, path in c.obj_list(d, "dimensions", "difficulty", 3):
        c.text(item, "name", path, 2, 30)
        c.score(item, "score", path, 1, 5)
        c.text(item, "note", path, 4, 220)
    c.str_list(d, "prerequisites", "difficulty", 2)
    c.text(d, "time_to_first_result", "difficulty", 2, 30)
    qs = c.obj_list(d, "quick_start", "difficulty", 1)
    for item, path in qs:
        c.text(item, "step", path, 2, 80)
        command = c.opt_text(item, "command", path, 1200)
        note = c.opt_text(item, "note", path, 400)
        if not command and not note:
            c.fail(path, "command 与 note 至少填写一项")
    c.str_list(d, "pitfalls", "difficulty", 1)

    # audience
    a = c.obj(content, "audience", "")
    c.text(a, "summary", "audience", 20, 600)
    for item, path in c.obj_list(a, "personas", "audience", 2):
        c.text(item, "name", path, 2, 40)
        c.choice(item, "fit", path, tuple(FIT_CLASSES.keys()))
        c.text(item, "reason", path, 15, 400)
    for item, path in c.obj_list(a, "not_suitable", "audience", 1):
        c.text(item, "name", path, 2, 40)
        c.text(item, "reason", path, 10, 300)

    # highlights
    for item, path in c.obj_list(content, "highlights", "", 3):
        c.text(item, "title", path, 2, 40)
        c.text(item, "detail", path, 15, 400)
        c.text(item, "evidence", path, 2, 160)

    # health
    h = c.obj(content, "health", "")
    c.text(h, "status", "health", 2, 16)
    c.choice(h, "tone", "health", TONES, optional=True)
    c.text(h, "summary", "health", 20, 700)
    for item, path in c.obj_list(h, "signals", "health", 3):
        c.text(item, "label", path, 2, 28)
        c.text(item, "value", path, 1, 60)
        c.choice(item, "tone", path, TONES)

    # risks
    for item, path in c.obj_list(content, "risks", "", 2):
        c.text(item, "title", path, 2, 50)
        c.text(item, "detail", path, 15, 500)
        c.choice(item, "severity", path, SEVERITIES)

    # alternatives
    for item, path in c.obj_list(content, "alternatives", "", 1):
        c.text(item, "name", path, 1, 50)
        c.opt_text(item, "url", path, 300)
        c.text(item, "positioning", path, 4, 120)
        c.text(item, "difference", path, 10, 400)
        c.text(item, "when_to_choose", path, 8, 300)

    # learning_path
    for item, path in c.obj_list(content, "learning_path", "", 2):
        c.text(item, "stage", path, 2, 30)
        c.text(item, "goal", path, 4, 100)
        c.str_list(item, "actions", path, 1)

    # scores
    for item, path in c.obj_list(content, "scores", "", 4):
        c.text(item, "name", path, 2, 30)
        c.score(item, "score", path, 0, 5)
        c.text(item, "note", path, 4, 220)

    c.text(content, "conclusion", "", 40, 1000)

    # sources (optional)
    sources = content.get("sources")
    if sources is not None:
        if not isinstance(sources, list):
            c.fail("sources", "必须是数组")
        else:
            for i, item in enumerate(sources):
                path = f"sources[{i}]"
                if not isinstance(item, dict):
                    c.fail(path, "必须是对象 {label, url}")
                    continue
                c.text(item, "label", path, 1, 60)
                url = c.opt_text(item, "url", path, 500)
                if url and not re.match(r"^https?://", url, re.I):
                    c.fail(f"{path}.url", "必须是 http(s) 链接")
    return c.errors


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def safe_url(value: Any) -> str:
    text = str(value or "").strip()
    return text if re.match(r"^https?://", text, re.I) else ""


def link(url: Any, label: str, cls: str = "") -> str:
    href = safe_url(url)
    if not href:
        return f"<span>{esc(label)}</span>"
    cls_attr = f' class="{esc(cls)}"' if cls else ""
    return f'<a{cls_attr} href="{esc(href)}" target="_blank" rel="noopener noreferrer">{esc(label)}</a>'


def paras(text: Any, cls: str = "") -> str:
    cls_attr = f' class="{esc(cls)}"' if cls else ""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", str(text or "")) if b.strip()]
    if not blocks:
        return f"<p{cls_attr}></p>"
    return "".join(f"<p{cls_attr}>{esc(b).replace(chr(10), '<br>')}</p>" for b in blocks)


def inline(text: Any) -> str:
    return esc(text).replace("\n", "<br>")


def parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def fmt_dt(value: Any, pattern: str = "%Y-%m-%d") -> str:
    dt = value if isinstance(value, datetime) else parse_dt(value)
    if not dt:
        return "—"
    return dt.astimezone().strftime(pattern)


def utc_offset_label(dt: datetime) -> str:
    offset = dt.astimezone().utcoffset() or datetime.now().astimezone().utcoffset()
    total = int(offset.total_seconds()) if offset else 0
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"UTC{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def fmt_dt_tz(value: Any) -> str:
    dt = value if isinstance(value, datetime) else parse_dt(value)
    if not dt:
        return "—"
    local = dt.astimezone()
    return f"{local.strftime('%Y-%m-%d %H:%M')}（{utc_offset_label(local)}）"


def rel_time(value: Any, ref: datetime | None) -> str:
    dt = parse_dt(value)
    if not dt:
        return "未知"
    ref = ref or datetime.now(timezone.utc)
    seconds = (ref - dt).total_seconds()
    if seconds < 0:
        return "刚刚"
    if seconds < 3600:
        return f"{max(1, int(seconds // 60))} 分钟前"
    if seconds < 86400:
        return f"{int(seconds // 3600)} 小时前"
    days = seconds / 86400
    if days < 30:
        return f"{int(days)} 天前"
    months = days / 30.44
    if months < 12:
        return f"{max(1, int(months))} 个月前"
    years = months / 12
    if years < 10:
        text = f"{years:.1f}".rstrip("0").rstrip(".")
        return f"{text} 年前"
    return f"{int(years)} 年前"


def human_duration(days: float | None) -> str:
    if days is None:
        return "—"
    if days < 1:
        return "不到 1 天"
    if days < 30:
        return f"{int(round(days))} 天"
    months_total = days / 30.44
    if months_total < 12:
        return f"{max(1, int(round(months_total)))} 个月"
    years = int(months_total // 12)
    months = int(round(months_total - years * 12))
    if months == 12:
        years += 1
        months = 0
    return f"{years} 年" if months == 0 else f"{years} 年 {months} 个月"


def fmt_int(value: Any) -> str:
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return "—"


def fmt_compact(value: Any) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    sign = "-" if num < 0 else ""
    num = abs(num)
    if num >= 1e8:
        text = f"{num / 1e8:.1f}".rstrip("0").rstrip(".")
        return f"{sign}{text} 亿"
    if num >= 1e4:
        text = f"{num / 1e4:.1f}".rstrip("0").rstrip(".")
        return f"{sign}{text} 万"
    return f"{sign}{fmt_int(num)}"


def fmt_pct(value: Any) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if 0 < num < 0.1:
        return "<0.1%"
    return f"{num:.1f}%"


def fmt_score(value: Any) -> str:
    if not _is_num(value):
        return "—"
    return f"{float(value):.1f}"


def number_attr(value: Any) -> str:
    """Render a validated numeric value safely for style attributes."""
    if _is_num(value):
        return f"{float(value):.2f}".rstrip("0").rstrip(".") or "0"
    return "0"


def dget(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    cur: Any = data
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return default
        cur = cur[key]
    return default if cur is None else cur


def chips(items: list[str], cls: str = "") -> str:
    c = f"chip {cls}".strip()
    return '<div class="chips">' + "".join(f'<span class="{c}">{esc(x)}</span>' for x in items) + "</div>"


def code_chips(items: list[str]) -> str:
    return "".join(f'<span class="code-chip">{esc(x)}</span>' for x in items)


# ---------------------------------------------------------------------------
# Section renderers
# ---------------------------------------------------------------------------

def render_hero(data: dict[str, Any], content: dict[str, Any], snapshot: datetime) -> str:
    repo = dget(data, "repo", default={}) or {}
    owner = repo.get("owner") or "owner"
    name = repo.get("name") or "repo"
    full_name = repo.get("full_name") or f"{owner}/{name}"
    repo_url = safe_url(repo.get("html_url")) or f"https://github.com/{full_name}"
    verdict = content["verdict"]

    lic = dget(data, "repo", "license", default={}) or {}
    lic_label = lic.get("spdx") or lic.get("name") or "未声明协议"
    if lic_label in ("NOASSERTION", "Other"):
        lic_label = lic.get("name") or "自定义协议"

    created = parse_dt(repo.get("created_at"))
    age_days = (snapshot - created).total_seconds() / 86400 if created else None
    pushed = repo.get("pushed_at")

    rel_list = dget(data, "releases", default=[]) or []
    latest_rel = rel_list[0] if rel_list and isinstance(rel_list[0], dict) else None
    rel_tag = (latest_rel or {}).get("tag") or "暂无"

    stats_issues = dget(data, "stats", "issues", default={}) or {}
    if stats_issues.get("available"):
        open_count = int(stats_issues.get("open") or 0)
        closed_count = stats_issues.get("closed")
        issue_sub = f"已关闭 {fmt_compact(closed_count)}"
    else:
        open_count = int(repo.get("open_issues_count") or 0)
        issue_sub = "含 PR 的开放数"

    contributors = dget(data, "contributors", default=[]) or []
    stars = int(repo.get("stars") or 0)
    forks = int(repo.get("forks") or 0)

    chips_html = [
        f'<span class="hero-chip is-accent">{esc(repo.get("language") or "语言未标注")}</span>',
        f'<span class="hero-chip">{esc(lic_label)}</span>',
    ]
    if repo.get("archived"):
        chips_html.append('<span class="hero-chip is-warn">已归档</span>')
    if repo.get("fork"):
        chips_html.append('<span class="hero-chip is-warn">Fork 仓库</span>')
    if repo.get("is_template"):
        chips_html.append('<span class="hero-chip">模板仓库</span>')
    for topic in (repo.get("topics") or [])[:3]:
        chips_html.append(f'<span class="hero-chip">#{esc(topic)}</span>')

    homepage = safe_url(repo.get("homepage"))
    actions = [f'<a class="btn btn-primary" href="{esc(repo_url)}" target="_blank" rel="noopener noreferrer">在 GitHub 查看 <span aria-hidden="true">↗</span></a>']
    if homepage and homepage.rstrip("/") != repo_url.rstrip("/"):
        actions.append(f'<a class="btn btn-ghost" href="{esc(homepage)}" target="_blank" rel="noopener noreferrer">访问项目官网 <span aria-hidden="true">↗</span></a>')

    desc_html = f'<p class="hero-desc">{inline(repo.get("description"))}</p>' if repo.get("description") else ""

    score = float(verdict["score"])
    pct = number_attr(score / 5 * 100)
    stats = [
        ("Stars 星标", fmt_compact(stars), fmt_int(stars), "GitHub 星标总数"),
        ("Forks 复刻", fmt_compact(forks), fmt_int(forks), "GitHub Fork 总数"),
        ("贡献者", fmt_int(len(contributors)), f"{len(contributors)} 位（贡献者接口样本）", "贡献者样本数"),
        ("开放 Issue", fmt_compact(open_count), fmt_int(open_count), issue_sub),
        ("仓库年龄", human_duration(age_days), f"创建于 {fmt_dt(created)}" if created else "创建时间未知", "从创建到数据快照"),
        ("最近推送", rel_time(pushed, snapshot), fmt_dt(pushed) if pushed else "未知", "最近一次 push 时间"),
        ("最新版本", rel_tag if latest_rel else "暂无", fmt_dt(latest_rel.get("published_at")) if latest_rel else "未发布 GitHub Release", "最新 Release"),
        ("开源协议", lic_label, lic.get("name") or "仓库未声明协议", "SPDX / License"),
    ]
    stats_html = "".join(
        f'<div class="stat"><span class="stat-label">{esc(label)}</span>'
        f'<strong class="stat-value" title="{esc(title)}">{esc(value)}</strong>'
        f'<span class="stat-sub" title="{esc(sub)}">{esc(sub)}</span></div>'
        for label, value, title, sub in stats
    )

    return f'''<section class="hero-wrap reveal" aria-label="报告速览">
  <div class="hero">
    <div class="hero-copy">
      <p class="eyebrow"><span class="pulse" aria-hidden="true"></span> Open Source Dossier <span class="sep">/</span> 项目洞察报告</p>
      <div class="repo-line"><a href="{esc(repo_url)}" target="_blank" rel="noopener noreferrer">{esc(owner)}</a><span class="slash">/</span><strong>{esc(name)}</strong></div>
      <h1 class="hero-title">{esc(name)}<span class="accent-dot" aria-hidden="true">.</span></h1>
      <p class="tagline">{inline(content["tagline"])}</p>
      {desc_html}
      <div class="hero-chips">{''.join(chips_html)}</div>
      <div class="hero-actions">{''.join(actions)}</div>
    </div>
    <aside class="verdict-panel" aria-label="编辑结论">
      <p class="panel-kicker">编辑结论 · Editor's Take</p>
      <div class="score-ring" style="--pct: {pct}" role="img" aria-label="综合评分 {fmt_score(score)} 分，满分 5 分">
        <div class="score-ring-inner"><span class="score-num">{fmt_score(score)}</span><span class="score-den">/ 5 · 综合评分</span></div>
      </div>
      <div class="verdict-copy">
        <span class="verdict-label">{esc(verdict["label"])}</span>
        <p class="verdict-best"><b>最适合：</b>{inline(verdict["best_for"])}</p>
      </div>
    </aside>
  </div>
  <div class="stat-strip">{stats_html}</div>
</section>'''


def sec_summary(ctx: dict[str, Any]) -> str:
    c = ctx["content"]
    v = c["verdict"]
    try_html = "".join(f"<li>{inline(x)}</li>" for x in v["try_if"])
    skip_html = "".join(f"<li>{inline(x)}</li>" for x in v["skip_if"])
    lead = paras(v["summary"], "lead-text")
    return f'''<div class="lead-card">
  {lead}
  <div class="best-for"><span class="tag">最适合</span><p>{inline(v["best_for"])}</p></div>
</div>
<div class="two-col">
  <div class="panel panel-good">
    <h3><span class="mark" aria-hidden="true">✓</span>建议尝试，如果……</h3>
    <ul class="tick-list">{try_html}</ul>
  </div>
  <div class="panel panel-warn">
    <h3><span class="mark" aria-hidden="true">✕</span>可以先跳过，如果……</h3>
    <ul class="cross-list">{skip_html}</ul>
  </div>
</div>'''


def sec_profile(ctx: dict[str, Any]) -> str:
    data, c, snapshot = ctx["data"], ctx["content"], ctx["snapshot"]
    repo = dget(data, "repo", default={}) or {}
    lic = repo.get("license") or {}
    full_name = repo.get("full_name") or "—"
    repo_url = safe_url(repo.get("html_url")) or f"https://github.com/{full_name}"
    lic_label = lic.get("spdx") or lic.get("name") or "未声明"
    if lic_label in ("NOASSERTION", "Other"):
        lic_label = lic.get("name") or "自定义协议"

    created = parse_dt(repo.get("created_at"))
    age_days = (snapshot - created).total_seconds() / 86400 if created else None
    pushed = repo.get("pushed_at")
    releases = dget(data, "releases", default=[]) or []
    latest_rel = releases[0] if releases and isinstance(releases[0], dict) else None
    latest_rel_html = "暂无 GitHub Release"
    if latest_rel:
        tag = latest_rel.get("tag") or "—"
        rel_url = safe_url(latest_rel.get("html_url")) or f"{repo_url}/releases"
        latest_rel_html = f'{link(rel_url, "Release " + tag)} <span class="muted">· {esc(fmt_dt(latest_rel.get("published_at")))}</span>'
    homepage = safe_url(repo.get("homepage"))
    homepage_html = link(homepage, homepage) if homepage else '<span class="muted">未填写官网</span>'
    license_html = f"{esc(lic_label)}" + (f' <span class="muted">· {esc(lic.get("name"))}</span>' if lic.get("name") and lic.get("name") != lic_label else "")
    contributors = dget(data, "contributors", default=[]) or []
    stats_issues = dget(data, "stats", "issues", default={}) or {}
    open_issue_note = "不含 PR" if stats_issues.get("available") else "含 PR"
    community_metrics = (
        f'★ {fmt_int(repo.get("stars"))} · Fork {fmt_int(repo.get("forks"))} · Watch {fmt_int(repo.get("subscribers"))} · '
        f'开放 Issue {fmt_int(repo.get("open_issues_count"))}（{open_issue_note}）'
    )
    size_mb = float(repo.get("size_kb") or 0) / 1024
    size_text = f"约 {size_mb:.1f} MB" if size_mb >= 0.1 else f"约 {int(repo.get('size_kb') or 0)} KB"

    facts = [
        ("仓库全名", link(repo_url, full_name + " ↗") + (f' <span class="muted">· {esc(repo.get("owner_type") or "")}</span>' if repo.get("owner_type") else "")),
        ("GitHub 原始描述", inline(repo.get("description")) if repo.get("description") else '<span class="muted">仓库未填写描述</span>'),
        ("主语言", esc(repo.get("language") or "未标注")),
        ("开源协议", license_html),
        ("默认分支", f'<span class="code-chip">{esc(repo.get("default_branch") or "—")}</span>'),
        ("仓库大小", esc(size_text) + f' <span class="muted">· {fmt_int(repo.get("size_kb"))} KB</span>'),
        ("创建时间", f'{esc(fmt_dt(created))}' + (f' <span class="muted">· 已有 {esc(human_duration(age_days))}</span>' if created else "")),
        ("最近推送", f'{esc(fmt_dt(pushed))} <span class="muted">· {esc(rel_time(pushed, snapshot))}</span>' if pushed else '<span class="muted">未知</span>'),
        ("最新 Release", latest_rel_html),
        ("项目官网", homepage_html),
        ("社区指标", esc(community_metrics)),
        ("数据快照", f'{esc(fmt_dt_tz(snapshot))} <span class="muted">· 贡献者样本 {fmt_int(len(contributors))} 位</span>'),
    ]
    facts_html = "".join(
        f'<div class="fact-item"><dt>{esc(k)}</dt><dd>{v}</dd></div>' for k, v in facts
    )

    notices: list[str] = []
    sel = data.get("selection") or {}
    if sel.get("method") == "search":
        warn_cls = " is-warn" if sel.get("confidence") == "low" else ""
        conf_cn = {"high": "高", "medium": "中", "low": "低"}.get(sel.get("confidence"), "未知")
        cand_html = ""
        candidates = sel.get("candidates") or []
        if candidates:
            rows = []
            for cand in candidates[:5]:
                url = safe_url(cand.get("html_url")) or f"https://github.com/{cand.get('full_name')}"
                desc = (cand.get("description") or "").strip()
                if len(desc) > 76:
                    desc = desc[:76] + "…"
                rows.append(
                    f'<li>{link(url, cand.get("full_name") or "—")} · ★ {fmt_int(cand.get("stars"))}'
                    + (f' · {esc(cand.get("language"))}' if cand.get("language") else "")
                    + (f' — {esc(desc)}' if desc else "") + "</li>"
                )
            cand_html = "<ul>" + "".join(rows) + "</ul>"
        notices.append(
            f'<div class="notice{warn_cls}"><strong>名称匹配说明 · 置信度：{esc(conf_cn)}</strong>'
            f'<p>{esc(sel.get("note") or "")}</p>{cand_html}</div>'
        )
    warnings = data.get("warnings") or []
    if warnings:
        warn_items = "".join(f"<li>{esc(w)}</li>" for w in warnings[:6])
        notices.append(f'<div class="notice is-warn"><strong>采集提示（部分数据缺失或需留意）</strong><ul>{warn_items}</ul></div>')

    topics = repo.get("topics") or []
    topics_html = ""
    if topics:
        topics_html = (
            '<div class="topic-row"><span class="label">Topics</span>'
            + chips([f"#{t}" for t in topics[:20]])
            + "</div>"
        )
    return f'<dl class="fact-grid">{facts_html}</dl>{"".join(notices)}{topics_html}'


def sec_purpose(ctx: dict[str, Any]) -> str:
    w = ctx["content"]["what_is_it"]
    caps = "".join(
        f'<div class="info-card"><span class="card-index">{i + 1:02d}</span>'
        f'<h4>{inline(item["title"])}</h4><p>{inline(item["detail"])}</p></div>'
        for i, item in enumerate(w["core_capabilities"])
    )
    flow = "".join(
        f'<li class="flow-step"><span class="flow-no">{i + 1:02d}</span>'
        f'<div class="flow-body"><h4>{inline(item["title"])}</h4><p>{inline(item["detail"])}</p></div></li>'
        for i, item in enumerate(w["how_it_works"])
    )
    cases = "".join(
        f'<div class="info-card"><span class="card-index">场景 {i + 1:02d}</span>'
        f'<h4>{inline(item["scenario"])}</h4><p>{inline(item["detail"])}</p></div>'
        for i, item in enumerate(w["use_cases"])
    )
    not_for = "".join(f"<li>{inline(x)}</li>" for x in w["not_for"])
    return f'''{paras(w["elevator_pitch"], "prose")}
<div class="callout callout-accent"><span class="callout-label">它解决的问题</span><p>{inline(w["problem"])}</p></div>
<h3 class="subhead">核心能力</h3>
<div class="card-grid cols-3">{caps}</div>
<h3 class="subhead">工作流程</h3>
<ol class="flow">{flow}</ol>
<h3 class="subhead">典型使用场景</h3>
<div class="card-grid cols-2">{cases}</div>
<div class="not-for"><h4>不建议用于</h4><ul>{not_for}</ul></div>'''


def _language_display(languages: list[dict[str, Any]], max_items: int = 8) -> list[dict[str, Any]]:
    clean: list[dict[str, Any]] = []
    for item in languages:
        if not isinstance(item, dict):
            continue
        try:
            pct = float(item.get("percent") or 0)
        except (TypeError, ValueError):
            pct = 0.0
        clean.append({"name": str(item.get("name") or "未知"), "percent": pct})
    clean.sort(key=lambda x: -x["percent"])
    if len(clean) <= max_items:
        return clean
    head = clean[: max_items - 1]
    rest = sum(x["percent"] for x in clean[max_items - 1:])
    return head + [{"name": "其他", "percent": round(rest, 2)}]


def sec_stack(ctx: dict[str, Any]) -> str:
    data, c = ctx["data"], ctx["content"]
    t = c["tech_stack"]
    languages = _language_display(dget(data, "languages", default=[]) or [])

    lang_html = ""
    if languages:
        segs = "".join(
            f'<span class="lang-seg lc-{i % 8}" style="width: {number_attr(l["percent"])}%" title="{esc(l["name"])} {fmt_pct(l["percent"])}"></span>'
            for i, l in enumerate(languages)
        )
        legend = "".join(
            f'<li><span class="lang-dot lc-{i % 8}"></span><span class="lang-name">{esc(l["name"])}</span>'
            f'<span class="lang-pct">{fmt_pct(l["percent"])}</span></li>'
            for i, l in enumerate(languages)
        )
        lang_html = f'''<div class="lang-panel">
  <div class="lang-head"><h3>GitHub 语言占比</h3><span>按仓库代码字节数统计（GitHub Linguist）</span></div>
  <div class="lang-bar" role="img" aria-label="主要编程语言占比">{segs}</div>
  <ul class="lang-legend">{legend}</ul>
</div>'''

    cats = "".join(
        f'<div class="tech-card"><h4>{inline(item["category"])}</h4>{chips(item["items"])}'
        + (f'<p>{inline(item["note"])}</p>' if item.get("note") else "") + "</div>"
        for item in t["categories"]
    )

    deps_html = ""
    if t.get("dependencies"):
        dep_rows: list[str] = []
        for dep in t["dependencies"]:
            evidence = dep.get("evidence") or ""
            evidence_html = f'<span class="code-chip">{esc(evidence)}</span>' if evidence else "—"
            dep_rows.append(
                f'<tr><td><strong>{inline(dep["name"])}</strong></td><td>{inline(dep["role"])}</td>'
                f'<td>{evidence_html}</td></tr>'
            )
        rows = "".join(dep_rows)
        deps_html = f'''<h3 class="subhead">关键依赖与组件</h3>
<div class="table-wrap"><table class="data-table">
  <thead><tr><th>依赖 / 组件</th><th>在项目中扮演的角色</th><th>证据来源</th></tr></thead>
  <tbody>{rows}</tbody>
</table></div>'''

    tooling_html = ""
    if t.get("tooling"):
        tooling_html = (
            '<div class="evidence-row" style="margin-top:16px"><span class="label">工程化 / 工具链</span>'
            + chips(t["tooling"], "blue") + "</div>"
        )

    manifests = dget(data, "manifests", default=[]) or []
    hints = dget(data, "ecosystem_hints", default=[]) or []
    evidence_bits: list[str] = []
    if manifests:
        evidence_bits.extend(code_chips([m.get("path") or "?" for m in manifests if isinstance(m, dict)]))
    else:
        evidence_bits.append('<span class="code-chip">未发现常见依赖清单</span>')
    evidence_html = (
        '<div class="evidence-row"><span class="label">数据佐证</span>'
        + chips(hints, "accent") + "".join(evidence_bits) + "</div>"
    ) if hints or evidence_bits else ""
    notes_html = f'<p class="disclaimer">技术栈说明：{inline(t["notes"])}</p>' if t.get("notes") else ""

    return f'''{lang_html}
{paras(t["overview"], "prose")}
<h3 class="subhead">技术栈分层</h3>
<div class="card-grid cols-2">{cats}</div>
<div class="arch-box"><span class="callout-label">架构与组织方式</span><p>{inline(t["architecture"])}</p></div>
{deps_html}
{tooling_html}
{evidence_html}
{notes_html}'''


def sec_difficulty(ctx: dict[str, Any]) -> str:
    d = ctx["content"]["difficulty"]
    level = int(d["level"])
    dots = "".join(f'<span class="dot{" on" if i < level else ""}"></span>' for i in range(5))
    dims = "".join(
        f'<div class="meter-row"><div class="meter-top"><span class="name">{inline(item["name"])}</span>'
        f'<span class="val">{fmt_score(item["score"])} / 5</span></div>'
        f'<div class="meter-track"><div class="meter-fill" style="width: {number_attr(float(item["score"]) / 5 * 100)}%"></div></div>'
        f'<p class="meter-note">{inline(item["note"])}</p></div>'
        for item in d["dimensions"]
    )
    prereq = "".join(f"<li>{inline(x)}</li>" for x in d["prerequisites"])
    steps = []
    for i, item in enumerate(d["quick_start"]):
        code = ""
        cmd = (item.get("command") or "").strip()
        if cmd:
            code = (
                '<div class="code-block"><pre><code>' + esc(cmd) + "</code></pre>"
                '<button class="copy-btn" type="button" aria-label="复制命令">复制</button></div>'
            )
        note = f'<p class="step-note">{inline(item.get("note"))}</p>' if item.get("note") else ""
        steps.append(
            f'<div class="step-card"><div class="step-head"><span class="step-no">{i + 1:02d}</span>'
            f'<span class="step-title">{inline(item["step"])}</span></div>{code}{note}</div>'
        )
    pitfalls = "".join(f"<li>{inline(x)}</li>" for x in d["pitfalls"])
    return f'''<div class="difficulty-banner">
  <div class="difficulty-score"><span class="big">{level}</span><span class="of">/ 5</span></div>
  <div class="difficulty-copy">
    <div class="difficulty-dots" aria-hidden="true">{dots}</div>
    <h3>{inline(d["label"])}</h3>
    {paras(d["summary"], "")}
  </div>
  <div class="time-box"><span>首次跑通预计</span><strong>{inline(d["time_to_first_result"])}</strong></div>
</div>
<div class="two-col uneven">
  <div>
    <h3 class="subhead">门槛拆解 <span class="subnote">1 = 轻松，5 = 很吃力</span></h3>
    <div class="meter-list">{dims}</div>
  </div>
  <div>
    <h3 class="subhead">动手前的准备</h3>
    <div class="prereq-box"><ul>{prereq}</ul></div>
  </div>
</div>
<h3 class="subhead">最小上手路径</h3>
<div class="steps">{''.join(steps)}</div>
<h3 class="subhead">容易踩的坑</h3>
<ul class="pitfall-list">{pitfalls}</ul>'''


def sec_audience(ctx: dict[str, Any]) -> str:
    a = ctx["content"]["audience"]
    personas = "".join(
        f'<div class="persona-card"><div class="persona-top"><span class="persona-avatar" aria-hidden="true">{i + 1:02d}</span>'
        f'<div><h4 class="persona-name">{inline(p["name"])}</h4>'
        f'<span class="fit-badge {FIT_CLASSES[p["fit"]]}">{esc(p["fit"])}</span></div></div>'
        f'<p>{inline(p["reason"])}</p></div>'
        for i, p in enumerate(a["personas"])
    )
    not_suitable = "".join(
        f"<li><strong>{inline(x['name'])}</strong>：{inline(x['reason'])}</li>" for x in a["not_suitable"]
    )
    return f'''{paras(a["summary"], "prose")}
<div class="persona-grid">{personas}</div>
<div class="not-suitable"><h4>可能不适合以下人群</h4><ul>{not_suitable}</ul></div>'''


def sec_highlights(ctx: dict[str, Any]) -> str:
    cards = "".join(
        f'<div class="info-card is-highlight"><span class="card-index">亮点 {i + 1:02d}</span>'
        f'<h4>{inline(item["title"])}</h4><p>{inline(item["detail"])}</p>'
        f'<span class="evidence"><b>依据</b> · {inline(item["evidence"])}</span></div>'
        for i, item in enumerate(ctx["content"]["highlights"])
    )
    return f'<div class="card-grid cols-3">{cards}</div>'


def sec_health(ctx: dict[str, Any]) -> str:
    data, c, snapshot = ctx["data"], ctx["content"], ctx["snapshot"]
    h = c["health"]
    tone = h.get("tone") or "good"
    if tone not in TONES:
        tone = "good"
    signals = "".join(
        f'<div class="signal tone-{esc(s["tone"])}"><span class="signal-label">{inline(s["label"])}</span>'
        f'<strong class="signal-value">{inline(s["value"])}</strong></div>'
        for s in h["signals"]
    )

    # --- commits panel
    commits = dget(data, "stats", "commits", default={}) or {}
    sample_size = int(commits.get("sample_size") or 0)
    capped = bool(commits.get("capped_at_100"))
    plus = "+" if capped else ""
    c30, c90 = int(commits.get("last_30_days") or 0), int(commits.get("last_90_days") or 0)
    authors = int(commits.get("unique_authors") or 0)
    latest_at = commits.get("latest_at")
    latest_author = commits.get("latest_author") or ""
    latest_message = (commits.get("latest_message") or "").strip()
    if len(latest_message) > 64:
        latest_message = latest_message[:64] + "…"
    latest_line = ""
    if latest_at:
        latest_line = (
            f'<p class="panel-note">最近一次提交在 <strong>{esc(rel_time(latest_at, snapshot))}</strong>'
            + (f'，由 {esc(latest_author)} 提交' if latest_author else "")
            + (f'：“{esc(latest_message)}”' if latest_message else "") + "。</p>"
        )
    if sample_size == 0:
        commits_body = '<p class="panel-note">未获取到提交记录，可能是空仓库或 API 受限。</p>'
    else:
        cap_note = (
            f"仅统计默认分支最近 {sample_size} 条提交样本（样本已封顶，实际次数可能更高）；"
            "30/90 天列表示样本内落在该时间窗口的提交数。" if capped else
            f"统计默认分支最近 {sample_size} 条提交样本；30/90 天列表示样本内落在该时间窗口的提交数。"
        )
        commits_body = f'''<div class="mini-metrics">
  <div class="mini-metric"><strong>{c30}{plus}</strong><span>近 30 天提交</span></div>
  <div class="mini-metric"><strong>{c90}{plus}</strong><span>近 90 天提交</span></div>
  <div class="mini-metric"><strong>{authors}</strong><span>样本内作者</span></div>
</div>{latest_line}<p class="panel-note">{esc(cap_note)}</p>'''
    commits_panel = f'<div class="data-panel"><h3>提交活跃度 <span>COMMITS</span></h3>{commits_body}</div>'

    # --- issues panel
    issues = dget(data, "stats", "issues", default={}) or {}
    if issues.get("available"):
        op, cl = int(issues.get("open") or 0), int(issues.get("closed") or 0)
        total = op + cl
        closed_pct = (cl * 100.0 / total) if total else 0.0
        if total == 0:
            issues_body = '<p class="panel-note">该仓库暂无 Issue 记录（或 Issue 功能未启用）。</p>'
        else:
            issues_body = f'''<div class="issue-nums">
  <div><strong>{fmt_int(op)}</strong><span>开放中</span></div>
  <div><strong>{fmt_int(cl)}</strong><span>已关闭</span></div>
</div>
<div class="ratio-track" role="img" aria-label="已关闭 Issue 占比 {closed_pct:.1f}%"><div class="ratio-closed" style="width: {number_attr(closed_pct)}%"></div></div>
<div class="ratio-note"><span>已关闭 {closed_pct:.1f}%</span><span>共 {fmt_int(total)} 个 Issue（不含 PR）</span></div>
<p class="panel-note">已关闭比例只反映数量，不代表每个 Issue 都已圆满解决；长期开放的问题可到 GitHub Issues 进一步查看。</p>'''
    else:
        repo_open = dget(data, "repo", "open_issues_count", default=0)
        issues_body = (
            f'<p class="panel-note">未获取到 Issue 的开/关分类计数。仓库当前共有 '
            f'<strong>{fmt_int(repo_open)}</strong> 个开放条目（GitHub 的该数字同时包含 Pull Request）。</p>'
        )
    issues_panel = f'<div class="data-panel"><h3>Issue 处理 <span>ISSUES</span></h3>{issues_body}</div>'

    # --- contributors panel
    contributors = dget(data, "contributors", default=[]) or []
    if contributors:
        rows = []
        for person in contributors[:5]:
            login = str(person.get("login") or "anonymous")
            share = float(person.get("share") or 0)
            is_bot = login.endswith("[bot]") or login.lower().endswith("-bot") or str(person.get("type")) == "Bot"
            bot_tag = '<span class="bot-tag">BOT</span>' if is_bot else ""
            rows.append(
                f'<div class="contrib-row"><span class="contrib-name" title="{esc(login)}">{esc(login)}{bot_tag}</span>'
                f'<span class="contrib-pct">{fmt_int(person.get("contributions"))} 次 · {share:.1f}%</span>'
                f'<div class="contrib-bar"><i style="width: {number_attr(min(100, max(0, share)))}%"></i></div></div>'
            )
        contrib_body = "".join(rows) + (
            f'<p class="panel-note">仅展示前 5 位；百分比为 GitHub 贡献者接口前 {len(contributors)} 位样本内的贡献次数占比，'
            "不代表全部历史贡献。带 BOT 标记的通常是自动化账号。</p>"
        )
    else:
        contrib_body = '<p class="panel-note">未获取到贡献者数据。</p>'
    contrib_panel = f'<div class="data-panel"><h3>贡献者集中度 <span>CONTRIBUTORS</span></h3>{contrib_body}</div>'

    # --- releases panel
    releases = dget(data, "releases", default=[]) or []
    if releases:
        rel_rows = []
        for rel in releases[:4]:
            tag = str(rel.get("tag") or "—")
            pre = '<span class="pre">预发布</span>' if rel.get("prerelease") else ""
            rel_url = safe_url(rel.get("html_url"))
            tag_html = link(rel_url, tag, "release-tag") if rel_url else f'<span class="release-tag">{esc(tag)}</span>'
            rel_rows.append(
                f'<li>{tag_html}{pre}<span class="release-date">{esc(fmt_dt(rel.get("published_at")))}</span></li>'
            )
        rel_body = (
            '<ul class="release-list">' + "".join(rel_rows) + "</ul>"
            f'<p class="panel-note">展示最近 {min(4, len(releases))} 个 Release（共采集 {len(releases)} 个）；'
            "版本节奏可结合发布日期判断。</p>"
        )
    else:
        rel_body = '<p class="panel-note">仓库没有发布 GitHub Release，可能直接以分支或标签交付。</p>'
    rel_panel = f'<div class="data-panel"><h3>最近版本 <span>RELEASES</span></h3>{rel_body}</div>'

    # --- community files
    cf = dget(data, "community_files", default={}) or {}
    docs = [
        ("readme", "README"), ("license", "LICENSE"), ("contributing", "CONTRIBUTING"),
        ("code_of_conduct", "行为准则"), ("security", "SECURITY"), ("changelog", "CHANGELOG"),
        ("issue_template", "Issue 模板"), ("pull_request_template", "PR 模板"),
        ("funding", "资助配置"), ("workflows", "CI 工作流"),
    ]
    doc_chips = "".join(
        f'<span class="doc-chip {"on" if cf.get(key) else "off"}">{esc(label)}</span>' for key, label in docs
    )
    community_health = dget(data, "community", "health_percentage")
    health_note = f'<span class="code-chip">GitHub 社区健康度 {esc(community_health)}%</span>' if isinstance(community_health, (int, float)) else ""
    doc_row = f'<div class="doc-row"><span class="label">社区档案</span>{doc_chips}{health_note}</div>'

    return f'''<div class="health-head"><span class="status-pill tone-{esc(tone)}">{inline(h["status"])}</span>{paras(h["summary"], "")}</div>
<div class="signal-grid">{signals}</div>
<div class="data-panels">{commits_panel}{issues_panel}{contrib_panel}{rel_panel}</div>
{doc_row}'''


def sec_risks(ctx: dict[str, Any]) -> str:
    cards = "".join(
        f'<div class="risk-card {SEVERITY_CLASS[r["severity"]]}"><div class="risk-head">'
        f'<span class="sev-tag">{esc(r["severity"])}风险</span><h4>{inline(r["title"])}</h4></div>'
        f'<p>{inline(r["detail"])}</p></div>'
        for r in ctx["content"]["risks"]
    )
    return f'<div class="risk-list">{cards}</div>'


def sec_alternatives(ctx: dict[str, Any]) -> str:
    rows = []
    for alt in ctx["content"]["alternatives"]:
        url = safe_url(alt.get("url"))
        name_html = f'<span class="alt-name">{inline(alt["name"])}</span>'
        if url:
            name_html += f'<a class="alt-link" href="{esc(url)}" target="_blank" rel="noopener noreferrer">访问项目 ↗</a>'
        rows.append(
            f'<tr><td>{name_html}</td><td>{inline(alt["positioning"])}</td>'
            f'<td>{inline(alt["difference"])}</td><td>{inline(alt["when_to_choose"])}</td></tr>'
        )
    return f'''<div class="table-wrap"><table class="data-table alt-table">
  <thead><tr><th>项目</th><th>一句话定位</th><th>与它的关键差异</th><th>什么时候选它</th></tr></thead>
  <tbody>{''.join(rows)}</tbody>
</table></div>
<p class="disclaimer">对比为基于公开生态信息的选型参考，不是严格 benchmark；技术选型前请核对各项目的最新文档与版本。</p>'''


def sec_path(ctx: dict[str, Any]) -> str:
    items = []
    for i, stage in enumerate(ctx["content"]["learning_path"]):
        actions = "".join(f"<li>{inline(a)}</li>" for a in stage["actions"])
        items.append(
            f'<li><span class="timeline-marker">{i + 1:02d}</span><div class="timeline-body">'
            f'<p class="timeline-stage">{inline(stage["stage"])}</p>'
            f'<h4>{inline(stage["goal"])}</h4><ul>{actions}</ul></div></li>'
        )
    return f'<ol class="timeline">{"".join(items)}</ol>'


def sec_scores(ctx: dict[str, Any]) -> str:
    c = ctx["content"]
    v = c["verdict"]
    bars = "".join(
        f'<div class="score-row"><div class="score-row-top"><span class="name">{inline(s["name"])}</span>'
        f'<span class="score-val">{fmt_score(s["score"])} / 5</span></div>'
        f'<div class="meter-track"><div class="meter-fill" style="width: {number_attr(float(s["score"]) / 5 * 100)}%"></div></div>'
        f'<p class="meter-note">{inline(s["note"])}</p></div>'
        for s in c["scores"]
    )
    return f'''<div class="score-layout">
  <div class="score-big-card">
    <p class="label">Overall · 综合评分</p>
    <div class="score-big-num">{fmt_score(v["score"])}<small>/ 5</small></div>
    <span class="verdict-label">{esc(v["label"])}</span>
  </div>
  <div class="score-bars">{bars}</div>
</div>
<p class="disclaimer">评分是报告生成者基于仓库公开信息做出的编辑判断（满分 5 分，分数越高越推荐），不是 GitHub 官方数据，也不等同于代码质量或安全审计。</p>'''


def sec_conclusion(ctx: dict[str, Any]) -> str:
    data, c, snapshot = ctx["data"], ctx["content"], ctx["snapshot"]
    verdict = c["verdict"]
    repo = dget(data, "repo", default={}) or {}
    repo_url = safe_url(repo.get("html_url")) or f"https://github.com/{repo.get('full_name') or ''}"

    api = data.get("api") or {}
    source_cn = {"gh": "GitHub CLI（gh）", "GITHUB_TOKEN": "环境变量 GITHUB_TOKEN", "GH_TOKEN": "环境变量 GH_TOKEN",
                 "anonymous": "匿名（未认证）"}.get(str(api.get("token_source") or ""), str(api.get("token_source") or "未知"))
    stats_commits = dget(data, "stats", "commits", default={}) or {}
    sample_size = int(stats_commits.get("sample_size") or 0)
    releases_count = int(dget(data, "stats", "releases_sampled", default=len(dget(data, "releases", default=[]) or [])) or 0)
    contrib_count = int(dget(data, "stats", "contributors_sampled", default=len(dget(data, "contributors", default=[]) or [])) or 0)

    limits = [
        f"数据快照：{fmt_dt_tz(snapshot)}；通过 GitHub REST API 采集，共 {fmt_int(api.get('requests_made', 0))} 次请求"
        + (f"（缓存命中 {fmt_int(api.get('cache_hits', 0))} 次）" if api.get("cache_hits") else "")
        + f"；认证方式：{source_cn}。星标、Fork、Issue 等均为该时点数值，之后会变化。",
        f"活跃度口径：提交统计仅基于默认分支最近 {sample_size} 条提交样本"
        + ("（样本封顶，实际提交数可能更高）" if stats_commits.get("capped_at_100") else "")
        + f"；Release 采集最近 {releases_count} 条；贡献者取前 {contrib_count} 位。样本不等于完整历史。",
        "编辑判断：“编辑结论 / 评分 / 使用门槛 / 适合人群 / 亮点 / 风险 / 同类对比”等由报告生成者基于 README、依赖清单、文件树与 API 数据二次分析得出，带有主观性；未实际安装、运行或审计代码。",
        "快速开始命令与版本要求摘自仓库 README 或清单文件；替代项目来自公开生态认知。执行前请以仓库最新官方文档为准，并自行评估安全与合规风险。",
    ]
    if dget(data, "tree", "truncated", default=False):
        limits.append("仓库文件树被 GitHub 截断，依赖清单与社区文件的识别可能不完整。")
    if dget(data, "readme", "truncated", default=False):
        limits.append("README 超过 60,000 字符，采集时已截断，报告可能未覆盖文末内容。")
    limits_html = "".join(f"<li>{esc(x)}</li>" for x in limits)

    sources: list[tuple[str, str]] = [("GitHub 仓库", repo_url)]
    for s in c.get("sources") or []:
        if isinstance(s, dict) and safe_url(s.get("url")):
            sources.append((str(s.get("label") or "来源"), safe_url(s.get("url"))))
    seen: set[str] = set()
    source_links = []
    for label, url in sources:
        if url in seen:
            continue
        seen.add(url)
        source_links.append(f'<a class="source-link" href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(label)} ↗</a>')
    sources_html = ""
    if source_links:
        sources_html = '<div class="sources">' + "".join(source_links) + "</div>"

    return f'''<div class="final-card">
  {paras(c["conclusion"], "final-text")}
  <div class="final-verdict">
    <span>综合建议</span><strong>{esc(verdict["label"])}</strong>
    <span>·</span><span>最适合：{inline(verdict["best_for"])}</span>
  </div>
</div>
<div class="methodology">
  <h3>数据来源与边界</h3>
  <ul>{limits_html}</ul>
  {sources_html}
</div>'''


SECTION_SPECS: list[tuple[str, str, str, str, Callable[[dict[str, Any]], str]]] = [
    ("summary", "执行摘要", "Executive Summary · 先看结论", "", sec_summary),
    ("profile", "项目基本信息", "Project Profile · 它是谁", "", sec_profile),
    ("purpose", "项目作用", "What It Does · 用来干啥", "", sec_purpose),
    ("stack", "语言与技术栈", "Tech Stack · 怎么造的", "", sec_stack),
    ("difficulty", "使用门槛", "Getting Started · 好不好上手", "", sec_difficulty),
    ("audience", "适合人群", "Who It's For · 谁该用", "", sec_audience),
    ("highlights", "核心亮点", "Highlights · 凭什么值得看", "", sec_highlights),
    ("health", "维护与社区健康度", "Health & Community · 还活跃吗", "", sec_health),
    ("risks", "风险与注意事项", "Risks · 要小心什么", "", sec_risks),
    ("alternatives", "同类项目对比", "Alternatives · 还有谁", "", sec_alternatives),
    ("path", "上手与进阶路径", "Learning Path · 怎么学", "", sec_path),
    ("scores", "编辑评分", "Scorecard · 综合打分", "", sec_scores),
    ("conclusion", "总结与数据说明", "Verdict & Method · 最后一句", "", sec_conclusion),
]


# ---------------------------------------------------------------------------
# Document assembly
# ---------------------------------------------------------------------------

def render_document(data: dict[str, Any], content: dict[str, Any]) -> str:
    errors = validate_content(content)
    if errors:
        raise ContentError(errors)
    if not isinstance(data, dict) or not isinstance(data.get("repo"), dict):
        raise ContentError(["data.json：缺少 repo 对象，请先运行 collect_repo.py 采集数据"])

    snapshot = parse_dt(data.get("collected_at")) or datetime.now().astimezone()
    ctx = {"data": data, "content": content, "snapshot": snapshot}

    hero_html = render_hero(data, content, snapshot)
    toc_items: list[str] = []
    mobile_items: list[str] = []
    sections_html: list[str] = []
    for idx, (sec_id, title, kicker, _subtitle, builder) in enumerate(SECTION_SPECS):
        no = f"{idx:02d}"
        body = builder(ctx)
        sections_html.append(f'''<section class="section reveal" id="{sec_id}">
  <header class="section-head">
    <span class="section-num" aria-hidden="true">{no}</span>
    <div><p class="section-kicker">{esc(kicker)}</p><h2>{esc(title)}</h2></div>
  </header>
  <div class="section-body">
{body}
  </div>
</section>''')
        toc_items.append(f'<li><a href="#{sec_id}"><span class="toc-no">{no}</span><span>{esc(title)}</span></a></li>')
        mobile_items.append(f'<li><a href="#{sec_id}"><span class="toc-no">{no}</span><span>{esc(title)}</span></a></li>')

    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    css = CSS_PATH.read_text(encoding="utf-8")
    js = JS_PATH.read_text(encoding="utf-8")
    repo = data["repo"]
    full_name = repo.get("full_name") or "repository"
    generated_at = datetime.now().astimezone()
    replacements = {
        "{{TITLE}}": esc(f"{full_name} 项目洞察报告 · RepoLens"),
        "{{DESCRIPTION}}": esc(f"{full_name}：{content['tagline']}（RepoLens 中文项目洞察报告）"),
        "{{CSS}}": css,
        "{{HERO}}": hero_html,
        "{{TOC}}": "\n            ".join(toc_items),
        "{{MOBILE_TOC}}": "\n            ".join(mobile_items),
        "{{SECTIONS}}": "\n\n".join(sections_html),
        "{{SNAPSHOT}}": esc(snapshot.astimezone().strftime("%Y-%m-%d %H:%M")),
        "{{GENERATED_AT}}": esc(generated_at.strftime("%Y-%m-%d %H:%M") + " " + utc_offset_label(generated_at)),
        "{{JS}}": js,
    }
    out = template
    for key, value in replacements.items():
        out = out.replace(key, value)
    leftovers = sorted(set(re.findall(r"\{\{[A-Z_]+\}\}", out)))
    if leftovers:
        raise RuntimeError(f"模板仍有未替换的占位符：{', '.join(leftovers)}")
    return out


def default_output_path(data: dict[str, Any], report_dir: Path = DEFAULT_REPORT_DIR) -> Path:
    full_name = str(dget(data, "repo", "full_name", default="repo"))
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", full_name).strip("-") or "repo"
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M")
    report_dir.mkdir(parents=True, exist_ok=True)
    candidate = report_dir / f"{slug}-{stamp}.html"
    n = 2
    while candidate.exists():
        candidate = report_dir / f"{slug}-{stamp}-{n}.html"
        n += 1
    return candidate


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"无法读取文件 {path}：{exc}") from None
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} 不是合法的 JSON：第 {exc.lineno} 行第 {exc.colno} 列 — {exc.msg}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RepoLens: render data.json + content.json into a standalone HTML report.")
    parser.add_argument("--data", required=True, help="Path to collected data.json")
    parser.add_argument("--content", required=True, help="Path to editor-written content.json")
    parser.add_argument("--out", help="Output HTML path (default: <skill>/reports/<owner>-<repo>-<timestamp>.html)")
    parser.add_argument("--open", action="store_true", help="Open the report in the default browser after rendering")
    args = parser.parse_args(argv)

    try:
        data = load_json(Path(args.data).expanduser())
        content = load_json(Path(args.content).expanduser())
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    try:
        html_text = render_document(data, content)
    except ContentError as exc:
        print(f"content.json 校验失败（{len(exc.errors)} 项），请修正后重新渲染：", file=sys.stderr)
        for err in exc.errors:
            print(f"  - {err}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError) as exc:
        print(f"ERROR: 渲染失败：{exc}", file=sys.stderr)
        return 2

    out_path = Path(args.out).expanduser().resolve() if args.out else default_output_path(data)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_text, encoding="utf-8")
    generated_at = datetime.now().astimezone()
    sections = len(SECTION_SPECS) + 1
    size_kb = len(html_text.encode("utf-8")) / 1024
    non_space = len(re.sub(r"\s+", "", html_text))
    print("RepoLens 报告已生成")
    print(f"  文件：{out_path}")
    print(f"  大小：{size_kb:.1f} KB；渲染于 {generated_at.strftime('%Y-%m-%d %H:%M')} {utc_offset_label(generated_at)}")
    print(f"  内容：{sections} 个板块（含速览）、{len(content.get('scores', []))} 项评分、{len(content.get('risks', []))} 条风险提示")
    print(f"  自检：单文件自包含，无外部脚本/样式/字体依赖；正文非空白字符约 {non_space:,}")
    if args.open:
        try:
            webbrowser.open(out_path.as_uri())
        except Exception as exc:  # noqa: BLE001
            print(f"  提示：无法自动打开浏览器（{exc}），请手动打开上述文件。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

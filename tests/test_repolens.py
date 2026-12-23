"""Unit tests for RepoLens collection and rendering helpers.

Run from the skill directory:
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import copy
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import collect_repo as cr  # noqa: E402
import render_report as rr  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def minimal_content() -> dict:
    """Smallest content object that should pass validate_content()."""
    return {
        "schema_version": 1,
        "tagline": "一个用于自动化测试的最小示例项目，展示报告渲染能力。",
        "verdict": {
            "score": 4.2,
            "label": "值得一试",
            "best_for": "需要在本地快速验证报告渲染流程的开发者与维护者",
            "summary": "这是一段用于测试执行摘要的文本，长度明显超过四十个字符，确保能够通过内容校验并正常渲染到页面中。第二句用来补足长度，让摘要读起来更自然一些，也顺便测试段落渲染。",
            "try_if": [
                "你需要在本地验证渲染流程是否正常。",
                "你想确认内容校验规则是否生效。",
            ],
            "skip_if": [
                "你不需要生成任何中文 HTML 报告。",
            ],
        },
        "what_is_it": {
            "elevator_pitch": "这是一个用于自动化测试的示例项目，它的主要作用是为报告渲染器提供一份结构完整、字段齐全的最小内容，帮助开发者确认模板、样式和脚本都能正常工作。它不连接任何真实服务，也不会发起网络请求。",
            "problem": "在缺少网络和真实仓库数据的情况下，很难验证报告渲染流程是否稳定，这个示例就是为了解决这个问题。",
            "core_capabilities": [
                {"title": "离线渲染", "detail": "不依赖网络即可生成完整的单文件 HTML 报告，方便在本地反复验证。"},
                {"title": "结构校验", "detail": "提供一份满足全部必填字段的最小内容，用于确认校验器不会误报。"},
                {"title": "稳定输出", "detail": "每次渲染都得到相同结构，便于测试断言检查板块数量和占位符。"},
            ],
            "how_it_works": [
                {"title": "准备数据", "detail": "构造一份最小的仓库数据与编辑内容，作为渲染器的输入。"},
                {"title": "执行渲染", "detail": "调用渲染函数合并模板、样式和脚本，输出单文件 HTML 文档。"},
            ],
            "use_cases": [
                {"scenario": "本地回归测试", "detail": "在修改模板或样式之后运行测试，确认报告结构没有被破坏。"},
                {"scenario": "演示与教学", "detail": "向新成员展示报告由哪些板块组成，以及每个板块需要哪些字段。"},
            ],
            "not_for": [
                "不适合作为真实项目的评估结论，所有文字仅用于测试。",
            ],
        },
        "tech_stack": {
            "overview": "这是一个纯 Python 的测试示例，用来覆盖技术栈板块的渲染路径，包括语言占比、技术栈分层、关键依赖表格和工程化工具链。所有数据均为虚构。",
            "categories": [
                {"category": "核心运行时", "items": ["Python 3.11+", "标准库"], "note": "仅用于测试的运行时描述。"},
                {"category": "工程与质量", "items": ["unittest"], "note": "测试使用标准库自带的 unittest。"},
            ],
            "architecture": "代码由采集脚本、渲染脚本、模板与静态资源组成，测试通过标准库 unittest 直接导入脚本模块并断言输出结构。",
            "dependencies": [
                {"name": "DemoLib", "role": "用于测试依赖表格渲染的占位组件。", "evidence": "demo.toml"},
            ],
            "tooling": ["unittest"],
            "notes": "测试数据，不代表真实项目。",
        },
        "difficulty": {
            "level": 2,
            "label": "较低门槛",
            "summary": "只需要会运行 Python 测试命令即可完成验证，整体门槛很低，适合用来检查环境是否就绪。",
            "dimensions": [
                {"name": "环境准备", "score": 1, "note": "只需要 Python 3.11 或更高版本。"},
                {"name": "语言基础", "score": 2, "note": "能看懂 JSON 与基础 Python 代码即可。"},
                {"name": "概念理解", "score": 2, "note": "理解采集与渲染两段式流程即可上手。"},
            ],
            "prerequisites": [
                "Python 3.11 或更高版本。",
                "能够在仓库根目录运行命令行。",
            ],
            "time_to_first_result": "约 5 分钟",
            "quick_start": [
                {"step": "运行单元测试", "command": "python -m unittest discover -s tests -v", "note": "在 skill 根目录执行。"},
            ],
            "pitfalls": [
                "示例内容仅用于测试，不要用于真实项目评估。",
            ],
        },
        "audience": {
            "summary": "适合需要维护报告模板与渲染脚本的开发者，也适合想了解报告结构的新成员；不打算修改代码的读者可以略过。",
            "personas": [
                {"name": "维护渲染脚本的开发者", "fit": "强烈推荐", "reason": "测试直接覆盖校验与渲染主路径，改动模板后能快速回归。"},
                {"name": "刚加入项目的新成员", "fit": "适合", "reason": "最小内容字段齐全，可以作为理解报告数据结构的入口。"},
            ],
            "not_suitable": [
                {"name": "只想看真实项目报告的读者", "reason": "这里的数据全部是虚构的，没有实际参考价值。"},
            ],
        },
        "highlights": [
            {"title": "最小内容即可通过校验", "detail": "所有必填字段都给出了刚好满足长度要求的示例，方便定位校验规则。", "evidence": "tests/test_repolens.py"},
            {"title": "覆盖渲染主路径", "detail": "测试会断言十三个板块全部出现，并且模板占位符都被正确替换。", "evidence": "tests/test_repolens.py"},
            {"title": "不依赖网络", "detail": "所有数据都在测试文件内构造，离线环境也能稳定运行。", "evidence": "tests/test_repolens.py"},
        ],
        "health": {
            "status": "稳定维护",
            "tone": "good",
            "summary": "测试夹具构造了一个提交活跃、Issue 关闭比例较高的示例仓库，用来验证健康度面板、贡献者面板和社区档案都能正常渲染。",
            "signals": [
                {"label": "提交频率", "value": "近 30 天 12 条（样本）", "tone": "good"},
                {"label": "Issue 处理", "value": "已关闭 98 / 开放 2", "tone": "good"},
                {"label": "贡献者结构", "value": "首位样本占比 80.0%", "tone": "neutral"},
            ],
        },
        "risks": [
            {"title": "数据为虚构内容", "detail": "所有指标和文字都只用于测试渲染，不能作为任何真实项目的判断依据。", "severity": "中"},
            {"title": "未覆盖真实网络请求", "detail": "单元测试不访问 GitHub API，采集脚本的网络行为需要在真实环境中另行验证。", "severity": "低"},
        ],
        "alternatives": [
            {
                "name": "DemoAlt",
                "url": "https://example.com/demo-alt",
                "positioning": "另一个用于测试同类项目对比表格的占位项目",
                "difference": "它只存在于测试夹具中，用来确认对比表格能正常生成行与链接。",
                "when_to_choose": "当你需要测试对比表格渲染时可以选择它。",
            },
        ],
        "learning_path": [
            {
                "stage": "第 1 步 · 跑通测试",
                "goal": "在本地成功运行单元测试并看到全部通过",
                "actions": ["在 skill 根目录执行 python -m unittest discover -s tests -v。"],
            },
            {
                "stage": "第 2 步 · 修改模板",
                "goal": "理解修改模板后如何用测试确认没有破坏结构",
                "actions": ["修改 assets/style.css 后重新运行测试，检查板块数量断言。"],
            },
        ],
        "scores": [
            {"name": "实用价值", "score": 4.0, "note": "作为回归测试夹具，能稳定覆盖校验与渲染主路径。"},
            {"name": "上手友好", "score": 4.5, "note": "只需要 Python 标准库即可运行，没有额外依赖。"},
            {"name": "文档与示例", "score": 4.0, "note": "字段含义在 references/content-schema.md 中有说明。"},
            {"name": "维护活跃度", "score": 3.5, "note": "示例数据为静态构造，需要随 schema 变化同步更新。"},
        ],
        "conclusion": "这份最小内容用于验证 RepoLens 的校验与渲染流程是否正常。它覆盖了全部十三个板块所需的字段，适合在修改模板、样式或校验规则后运行测试确认没有回归。",
        "sources": [
            {"label": "示例来源", "url": "https://example.com/demo"},
        ],
    }


def minimal_data() -> dict:
    """Small but complete data.json-shaped fixture for offline render tests."""
    return {
        "schema_version": 1,
        "collected_at": "2026-12-23T10:00:00+08:00",
        "input": {"type": "slug", "raw": "demo/demo", "owner": "demo", "repo": "demo", "normalized": "demo/demo"},
        "selection": {"method": "direct", "query": None, "confidence": "high",
                      "note": "直接按输入定位到 demo/demo。", "candidates": []},
        "repo": {
            "full_name": "demo/demo", "name": "demo", "owner": "demo", "owner_type": "User",
            "html_url": "https://github.com/demo/demo",
            "description": "A tiny demo repository for renderer tests.",
            "homepage": "", "topics": ["demo", "test"], "default_branch": "main",
            "language": "Python", "license": {"spdx": "MIT", "name": "MIT License"},
            "stars": 1234, "forks": 56, "subscribers": 7, "open_issues_count": 3, "size_kb": 2048,
            "created_at": "2020-01-01T00:00:00Z", "updated_at": "2026-12-20T00:00:00Z",
            "pushed_at": "2026-12-22T00:00:00Z",
            "archived": False, "disabled": False, "fork": False, "is_template": False,
            "has_issues": True, "has_discussions": False, "has_wiki": False, "has_pages": False,
            "visibility": "public",
        },
        "languages": [
            {"name": "Python", "bytes": 1000, "percent": 96.5},
            {"name": "Shell", "bytes": 36, "percent": 3.5},
        ],
        "stats": {
            "issues": {"open": 2, "closed": 98, "available": True},
            "commits": {
                "sample_size": 100, "capped_at_100": True, "latest_at": "2026-12-22T00:00:00Z",
                "latest_message": "Update docs", "latest_author": "alice",
                "last_30_days": 12, "last_90_days": 30, "last_365_days": 80, "unique_authors": 4,
            },
            "contributors_sampled": 2, "releases_sampled": 1,
        },
        "top_level": [{"name": "README.md", "type": "file"}],
        "tree": {"total_entries": 10, "blob_count": 8, "truncated": False,
                 "ci_workflows": ["ci.yml"], "infra_files": []},
        "community_files": {
            "readme": True, "license": True, "contributing": True, "code_of_conduct": False,
            "security": False, "changelog": True, "issue_template": True,
            "pull_request_template": False, "funding": False, "workflows": True, "docker": False,
        },
        "ecosystem_hints": ["Python 项目"],
        "manifests": [
            {"path": "pyproject.toml", "kind": "pyproject.toml", "size": 200,
             "data": {"requires_python": ">=3.11"}, "excerpt": "[project]"},
        ],
        "readme": {"path": "README.md", "text": "# Demo\n", "length": 7, "truncated": False},
        "contributors": [
            {"login": "alice", "contributions": 80, "type": "User", "share": 80.0},
            {"login": "dependabot[bot]", "contributions": 20, "type": "Bot", "share": 20.0},
        ],
        "releases": [
            {"tag": "v1.0.0", "name": "v1.0.0", "published_at": "2026-12-01T00:00:00Z",
             "prerelease": False, "html_url": "https://github.com/demo/demo/releases/tag/v1.0.0",
             "body_excerpt": "First release"},
        ],
        "recent_commits": [
            {"sha": "abc1234", "date": "2026-12-22T00:00:00Z", "author": "alice", "message": "Update docs"},
        ],
        "recent_issues": [],
        "community": {"health_percentage": 80, "code_of_conduct": None, "files": {}},
        "api": {"authenticated": True, "token_source": "gh", "requests_made": 5,
                "cache_hits": 0, "rate_remaining": 4995, "rate_limit": 5000},
        "warnings": [],
    }


# ---------------------------------------------------------------------------
# collect_repo.py tests
# ---------------------------------------------------------------------------

class ParseInputTests(unittest.TestCase):
    def test_github_url(self):
        parsed = cr.parse_input("https://github.com/fastapi/fastapi")
        self.assertEqual(parsed["type"], "url")
        self.assertEqual(parsed["normalized"], "fastapi/fastapi")

    def test_url_with_tree_and_suffix(self):
        parsed = cr.parse_input("github.com/fastapi/fastapi/tree/master/docs?tab=readme#top")
        self.assertEqual(parsed["type"], "url")
        self.assertEqual(parsed["owner"], "fastapi")
        self.assertEqual(parsed["repo"], "fastapi")

    def test_url_with_git_suffix(self):
        parsed = cr.parse_input("https://github.com/owner/repo.git")
        self.assertEqual(parsed["normalized"], "owner/repo")

    def test_ssh_clone_url(self):
        parsed = cr.parse_input("git@github.com:owner/repo.git")
        self.assertEqual(parsed["type"], "url")
        self.assertEqual(parsed["normalized"], "owner/repo")

    def test_slug(self):
        parsed = cr.parse_input("  fastapi/fastapi  ")
        self.assertEqual(parsed["type"], "slug")
        self.assertEqual(parsed["owner"], "fastapi")
        self.assertEqual(parsed["repo"], "fastapi")

    def test_project_name(self):
        parsed = cr.parse_input("  FastAPI   framework ")
        self.assertEqual(parsed["type"], "name")
        self.assertEqual(parsed["query"], "FastAPI framework")

    def test_empty_input_raises(self):
        with self.assertRaises(cr.GithubError):
            cr.parse_input("   ")


class LoadEnvFileTests(unittest.TestCase):
    def test_loads_without_overriding_existing_vars(self):
        import os
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "# comment\nexport REPOLENS_TEST_TOKEN=\"abc123\"\nREPOLENS_TEST_EXISTING=new\nBAD LINE\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"REPOLENS_TEST_EXISTING": "keep"}, clear=False):
                os.environ.pop("REPOLENS_TEST_TOKEN", None)
                loaded = cr.load_env_file(env_file)
                self.assertIn("REPOLENS_TEST_TOKEN", loaded)
                self.assertEqual(os.environ["REPOLENS_TEST_TOKEN"], "abc123")
                self.assertEqual(os.environ["REPOLENS_TEST_EXISTING"], "keep")
                self.assertNotIn("REPOLENS_TEST_EXISTING", loaded)
                os.environ.pop("REPOLENS_TEST_TOKEN", None)

    def test_missing_file_is_silent(self):
        self.assertEqual(cr.load_env_file(Path("definitely-missing-repolens.env")), [])


class ChooseCandidateTests(unittest.TestCase):
    def test_exact_name_beats_larger_runner_up(self):
        candidates = [
            {"name": "fastapi-cli", "full_name": "fastapi/fastapi-cli", "html_url": "https://github.com/fastapi/fastapi-cli",
             "description": "CLI", "language": "Python", "stargazers_count": 500},
            {"name": "fastapi", "full_name": "fastapi/fastapi", "html_url": "https://github.com/fastapi/fastapi",
             "description": "Framework", "language": "Python", "stargazers_count": 100000},
        ]
        top, shortlist, confidence, note = cr.choose_candidate(candidates, "fastapi")
        self.assertEqual(top["full_name"], "fastapi/fastapi")
        self.assertEqual(confidence, "high")
        self.assertTrue(top["exact_name_match"])
        self.assertEqual(shortlist[0]["full_name"], "fastapi/fastapi")
        self.assertIn("fastapi/fastapi", note)

    def test_ambiguous_exact_names_are_medium_confidence(self):
        candidates = [
            {"name": "lens", "full_name": "alpha/lens", "html_url": "https://github.com/alpha/lens",
             "description": "A", "language": "Go", "stargazers_count": 1000},
            {"name": "lens", "full_name": "beta/lens", "html_url": "https://github.com/beta/lens",
             "description": "B", "language": "Rust", "stargazers_count": 900},
        ]
        top, shortlist, confidence, _note = cr.choose_candidate(candidates, "lens")
        self.assertEqual(top["full_name"], "alpha/lens")
        self.assertEqual(confidence, "medium")
        self.assertEqual(len(shortlist), 2)

    def test_no_exact_match_is_low_confidence(self):
        candidates = [
            {"name": "lens-core", "full_name": "someone/lens-core", "html_url": "https://github.com/someone/lens-core",
             "description": "core", "language": "Python", "stargazers_count": 300},
            {"name": "lens-tools", "full_name": "other/lens-tools", "html_url": "https://github.com/other/lens-tools",
             "description": "tools", "language": "Python", "stargazers_count": 290},
        ]
        top, _shortlist, confidence, note = cr.choose_candidate(candidates, "lens")
        self.assertEqual(confidence, "low")
        self.assertIn("建议向用户确认", note)
        self.assertFalse(top["exact_name_match"])

    def test_no_candidates_raises(self):
        with self.assertRaises(cr.GithubError):
            cr.choose_candidate([], "nothing")


class ParseManifestTests(unittest.TestCase):
    def test_pyproject(self):
        text = """
[build-system]
requires = ["pdm-backend"]
build-backend = "pdm.backend"

[project]
name = "demo"
version = "1.2.3"
description = "Demo project"
requires-python = ">=3.11"
dependencies = ["starlette>=1.0", "pydantic>=2"]

[project.optional-dependencies]
standard = ["uvicorn>=0.12", "httpx>=0.23"]

[project.scripts]
demo = "demo.cli:main"
"""
        parsed = cr.parse_manifest("pyproject.toml", text)
        self.assertEqual(parsed["name"], "demo")
        self.assertEqual(parsed["version"], "1.2.3")
        self.assertEqual(parsed["requires_python"], ">=3.11")
        self.assertEqual(parsed["dependencies"], ["starlette>=1.0", "pydantic>=2"])
        self.assertEqual(parsed["optional_dependencies"]["standard"], ["uvicorn>=0.12", "httpx>=0.23"])
        self.assertEqual(parsed["scripts"], {"demo": "demo.cli:main"})
        self.assertEqual(parsed["build_backend"], "pdm.backend")
        self.assertEqual(parsed["build_requires"], ["pdm-backend"])

    def test_package_json(self):
        text = json.dumps({
            "name": "demo-web",
            "version": "0.1.0",
            "license": "MIT",
            "packageManager": "pnpm@9.0.0",
            "engines": {"node": ">=20"},
            "scripts": {"dev": "vite", "build": "vite build"},
            "dependencies": {"react": "^19.0.0"},
            "devDependencies": {"vite": "^6.0.0"},
        })
        parsed = cr.parse_manifest("package.json", text)
        self.assertEqual(parsed["name"], "demo-web")
        self.assertEqual(parsed["license"], "MIT")
        self.assertEqual(parsed["engines"], {"node": ">=20"})
        self.assertEqual(parsed["scripts"]["dev"], "vite")
        self.assertEqual(parsed["dependencies"], [{"name": "react", "version": "^19.0.0"}])
        self.assertEqual(parsed["dev_dependencies"], [{"name": "vite", "version": "^6.0.0"}])

    def test_go_mod(self):
        text = """module github.com/demo/demo

go 1.23

require (
\tgithub.com/a/b v1.2.3
\tgithub.com/c/d v0.4.0 // indirect
)
"""
        parsed = cr.parse_manifest("go.mod", text)
        self.assertEqual(parsed["module"], "github.com/demo/demo")
        self.assertEqual(parsed["go_version"], "1.23")
        self.assertEqual([r["name"] for r in parsed["requires"]], ["github.com/a/b", "github.com/c/d"])

    def test_requirements_txt(self):
        text = "# comment\n-r base.txt\nfastapi>=0.100\n\nuvicorn\n"
        parsed = cr.parse_manifest("requirements.txt", text)
        self.assertEqual(parsed["requirements"], ["fastapi>=0.100", "uvicorn"])

    def test_malformed_manifest_returns_error(self):
        parsed = cr.parse_manifest("package.json", "{not json")
        self.assertIn("parse_error", parsed)

    def test_select_manifest_paths_skips_vendored(self):
        paths = [
            "package.json",
            "node_modules/foo/package.json",
            "packages/web/package.json",
            "docs/requirements.txt",
            "pyproject.toml",
        ]
        selected = cr.select_manifest_paths(paths)
        self.assertIn("package.json", selected)
        self.assertIn("pyproject.toml", selected)
        self.assertNotIn("node_modules/foo/package.json", selected)
        self.assertNotIn("docs/requirements.txt", selected)


# ---------------------------------------------------------------------------
# render_report.py tests
# ---------------------------------------------------------------------------

class ValidateContentTests(unittest.TestCase):
    def test_minimal_content_is_valid(self):
        self.assertEqual(rr.validate_content(minimal_content()), [])

    def test_example_content_is_valid(self):
        example = ROOT / "examples" / "report_content.example.json"
        if not example.exists():
            self.skipTest("example content not found")
        content = json.loads(example.read_text(encoding="utf-8"))
        self.assertEqual(rr.validate_content(content), [])

    def test_errors_report_exact_paths(self):
        content = minimal_content()
        content["verdict"]["score"] = 7
        content["audience"]["personas"][0]["fit"] = "非常推荐"
        content["risks"][0]["severity"] = "严重"
        content["highlights"] = content["highlights"][:2]
        content["difficulty"]["quick_start"][0].pop("command")
        content["difficulty"]["quick_start"][0].pop("note")
        del content["tagline"]

        errors = rr.validate_content(content)
        joined = "\n".join(errors)
        self.assertIn("verdict.score", joined)
        self.assertIn("audience.personas[0].fit", joined)
        self.assertIn("risks[0].severity", joined)
        self.assertIn("highlights", joined)
        self.assertIn("difficulty.quick_start[0]", joined)
        self.assertIn("tagline", joined)

    def test_non_object_content(self):
        errors = rr.validate_content(["not", "an", "object"])
        self.assertEqual(len(errors), 1)
        self.assertIn("JSON 对象", errors[0])


class RenderDocumentTests(unittest.TestCase):
    def test_renders_all_thirteen_sections_without_placeholders(self):
        html = rr.render_document(minimal_data(), minimal_content())

        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        expected_ids = [spec[0] for spec in rr.SECTION_SPECS]
        self.assertEqual(len(expected_ids), 13)
        found_ids = re.findall(r'<section class="section reveal" id="([^"]+)">', html)
        self.assertEqual(found_ids, expected_ids)

        self.assertIsNone(re.search(r"\{\{[A-Z_]+\}\}", html))
        self.assertIsNone(re.search(r"<script[^>]+\bsrc\s*=", html, re.I))
        self.assertIsNone(re.search(r"<link[^>]+\bhref\s*=\s*[\"']https?://", html, re.I))
        self.assertIsNone(re.search(r"@import\s+(?:url\()?\s*[\"']?https?://", html, re.I))
        self.assertIsNone(re.search(r"url\(\s*[\"']?https?://", html, re.I))

        # Content and data both flow into the page.
        self.assertIn("demo/demo", html)
        self.assertIn("一个用于自动化测试的最小示例项目", html)
        self.assertIn("DemoLib", html)
        self.assertIn("dependabot[bot]", html)
        self.assertIn("名称匹配说明", rr.render_document(
            {**minimal_data(), "selection": {
                "method": "search", "query": "demo", "confidence": "low",
                "note": "候选不确定，建议向用户确认。",
                "candidates": [{"full_name": "demo/demo", "html_url": "https://github.com/demo/demo",
                                "stars": 1234, "description": "demo", "language": "Python"}],
            }},
            minimal_content(),
        ))

    def test_renders_sparse_data_without_crashing(self):
        sparse_data = {
            "collected_at": "2026-12-23T10:00:00+08:00",
            "selection": {"method": "direct", "confidence": "high", "note": "直接定位。"},
            "repo": {"full_name": "sparse/sparse", "name": "sparse", "owner": "sparse"},
        }
        html = rr.render_document(sparse_data, minimal_content())
        self.assertIn("sparse/sparse", html)
        self.assertIn("未声明协议", html)
        self.assertIn("未获取到提交记录", html)
        self.assertIn("未获取到贡献者数据", html)
        self.assertIn("仓库没有发布 GitHub Release", html)
        self.assertIsNone(re.search(r"\{\{[A-Z_]+\}\}", html))

    def test_content_errors_raise_content_error(self):
        content = minimal_content()
        content["tagline"] = "太短"
        with self.assertRaises(rr.ContentError) as ctx:
            rr.render_document(minimal_data(), content)
        self.assertTrue(any("tagline" in e for e in ctx.exception.errors))

    def test_default_output_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = rr.default_output_path(minimal_data(), Path(tmp))
            self.assertEqual(path.parent, Path(tmp))
            self.assertRegex(path.name, r"^demo-demo-\d{8}-\d{4}\.html$")
            path.write_text("x", encoding="utf-8")
            second = rr.default_output_path(minimal_data(), Path(tmp))
            self.assertNotEqual(path, second)
            self.assertRegex(second.name, r"^demo-demo-\d{8}-\d{4}-\d+\.html$")


class EscapingTests(unittest.TestCase):
    def test_user_text_is_escaped(self):
        content = minimal_content()
        content["verdict"]["label"] = '<b>推荐</b>'
        html = rr.render_document(minimal_data(), content)
        self.assertNotIn("<b>推荐</b>", html)
        self.assertIn("&lt;b&gt;推荐&lt;/b&gt;", html)

    def test_javascript_url_is_not_linked(self):
        content = minimal_content()
        content["alternatives"][0]["url"] = "javascript:alert(1)"
        html = rr.render_document(minimal_data(), content)
        self.assertNotIn("javascript:alert", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)

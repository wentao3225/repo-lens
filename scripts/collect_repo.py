#!/usr/bin/env python3
"""RepoLens GitHub collector (standard library only, Python 3.11+).

Accepts a GitHub URL, an ``owner/repo`` slug, or a project name, then collects
public repository evidence and writes a single ``data.json`` snapshot plus a
``README.snapshot.md`` for the report writer.

Usage:
    python collect_repo.py <url|owner/repo|project name> [--out data.json]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib import error, parse, request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCHEMA_VERSION = 1
SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CACHE_DIR = SKILL_DIR / ".cache" / "http"
DEFAULT_WORK_DIR = SKILL_DIR / ".cache" / "work"
DEFAULT_API_BASE = "https://api.github.com"
USER_AGENT = "RepoLens/1.0 (+https://github.com; static repo dossier generator)"
README_LIMIT = 60_000
EXCERPT_LIMIT = 6_000
MAX_MANIFESTS = 10
MAX_MANIFEST_BYTES = 400_000


class GithubError(RuntimeError):
    """A readable error raised for GitHub/API failures."""

    def __init__(self, message: str, status: int | None = None, hint: str | None = None):
        super().__init__(message)
        self.status = status
        self.hint = hint


# ---------------------------------------------------------------------------
# Input parsing & candidate matching
# ---------------------------------------------------------------------------

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _valid_slug(owner: str, repo: str) -> bool:
    if repo.endswith(".git"):
        repo = repo[:-4]
    return bool(_OWNER_RE.match(owner) and _REPO_RE.match(repo) and repo not in {".", ".."})


def parse_input(raw: str) -> dict[str, Any]:
    """Classify user input as a GitHub URL, owner/repo slug, or project name."""
    text = (raw or "").strip().strip("<>\"'“”‘’")
    if not text:
        raise GithubError("输入为空：请提供 GitHub 仓库链接、owner/repo 或项目名。")

    # SSH clone URL: git@github.com:owner/repo.git
    m = re.match(r"^(?:ssh://)?git@github\.com[:/]([^/\s]+)/([^/\s#?]+)", text, re.I)
    if m:
        owner, repo = parse.unquote(m.group(1)), parse.unquote(m.group(2))
        if _valid_slug(owner, repo):
            return {"type": "url", "raw": raw, "owner": owner, "repo": repo.removesuffix(".git"),
                    "normalized": f"{owner}/{repo.removesuffix('.git')}"}

    # Web URL (with or without scheme), including /tree/..., ?tab=..., #readme
    m = re.match(
        r"^(?:(?:https?://)?(?:www\.)?github\.com/)([^/\s?#]+)/([^/\s?#]+)",
        text,
        re.I,
    )
    if m:
        owner = parse.unquote(m.group(1))
        repo = parse.unquote(m.group(2)).removesuffix(".git")
        if _valid_slug(owner, repo):
            return {"type": "url", "raw": raw, "owner": owner, "repo": repo,
                    "normalized": f"{owner}/{repo}"}
        raise GithubError(f"无法从链接中解析出合法的 owner/repo：{raw}")

    # Explicit owner/repo slug
    slug = text.removesuffix(".git").strip("/")
    if slug.count("/") == 1 and " " not in slug:
        owner, repo = slug.split("/", 1)
        if _valid_slug(owner, repo):
            return {"type": "slug", "raw": raw, "owner": owner, "repo": repo,
                    "normalized": f"{owner}/{repo}"}

    return {"type": "name", "raw": raw, "query": " ".join(text.split())}


def score_candidate(candidate: dict[str, Any], query: str) -> tuple[float, bool]:
    """Rank a search hit by exact-name match first, then popularity."""
    name = str(candidate.get("name", "")).lower()
    full = str(candidate.get("full_name", "")).lower()
    q = query.lower().strip()
    stars = int(candidate.get("stargazers_count") or 0)
    score = math.log10(stars + 1) * 10.0
    exact_name = name == q
    if full == q:
        score += 200.0
    if exact_name:
        score += 100.0
    elif q in name:
        score += 25.0
    elif q in full:
        score += 10.0
    else:
        score -= 30.0
    return round(score, 3), exact_name


def choose_candidate(candidates: list[dict[str, Any]], query: str) -> tuple[dict[str, Any], list[dict[str, Any]], str, str]:
    """Pick the best hit and describe how confident that pick is."""
    ranked: list[dict[str, Any]] = []
    for item in candidates:
        score, exact = score_candidate(item, query)
        ranked.append({
            "full_name": item.get("full_name"),
            "html_url": item.get("html_url"),
            "description": item.get("description"),
            "language": item.get("language"),
            "stars": int(item.get("stargazers_count") or 0),
            "score": score,
            "exact_name_match": exact,
        })
    ranked.sort(key=lambda c: (-c["score"], -c["stars"], c["full_name"] or ""))
    if not ranked:
        raise GithubError(f"GitHub 上没搜到名为「{query}」的仓库。")

    top = ranked[0]
    runner_up = ranked[1] if len(ranked) > 1 else None
    exact_hits = [c for c in ranked if c["exact_name_match"]]

    if top["full_name"].lower() == query.lower():
        confidence = "high"
    elif top["exact_name_match"]:
        if not runner_up or runner_up["stars"] == 0 or top["stars"] >= runner_up["stars"] * 1.5:
            confidence = "high"
        else:
            confidence = "medium"
    else:
        ratio = (top["score"] / runner_up["score"]) if runner_up and runner_up["score"] > 0 else 99
        confidence = "medium" if ratio >= 1.35 and top["stars"] >= 100 else "low"

    if confidence == "low":
        note = (f"项目名「{query}」没有精确同名命中，已按星标与相关度暂选 {top['full_name']}。"
                "建议向用户确认，或让用户从候选中指定 owner/repo。")
    else:
        note = f"按项目名「{query}」检索，按名称精确度与星标数匹配到 {top['full_name']}。"

    # Keep the top exact hits plus the overall top 5, without duplicates.
    shortlist: list[dict[str, Any]] = []
    seen: set[str] = set()
    for c in ranked:
        if c is top or c in exact_hits[:3] or len(shortlist) < 4:
            if c["full_name"] not in seen:
                shortlist.append(c)
                seen.add(c["full_name"])
        if len(shortlist) >= 6:
            break
    return top, shortlist, confidence, note


# ---------------------------------------------------------------------------
# GitHub API client
# ---------------------------------------------------------------------------

def load_env_file(path: Path | None = None) -> list[str]:
    """Load KEY=VALUE pairs from <skill>/.env without overriding real env vars."""
    env_path = path or (SKILL_DIR / ".env")
    loaded: list[str] = []
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return loaded
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            loaded.append(key)
    return loaded


def discover_token() -> tuple[str | None, str]:
    """Prefer explicit env tokens, then an authenticated GitHub CLI session."""
    for env_name in ("GITHUB_TOKEN", "GH_TOKEN"):
        value = (os.environ.get(env_name) or "").strip()
        if value:
            return value, env_name
    gh = shutil.which("gh")
    if gh:
        try:
            proc = subprocess.run([gh, "auth", "token"], capture_output=True, text=True,
                                  timeout=8, encoding="utf-8", errors="replace")
            token = (proc.stdout or "").strip()
            if proc.returncode == 0 and token:
                return token, "gh"
        except (OSError, subprocess.SubprocessError):
            pass
    return None, "anonymous"


class GithubClient:
    def __init__(self, *, token: str | None, token_source: str, cache_dir: Path,
                 cache_ttl: int = 1800, refresh: bool = False, timeout: int = 30,
                 api_base: str = DEFAULT_API_BASE, proxy: str | None = None):
        self.token = token
        self.token_source = token_source
        self.cache_dir = cache_dir
        self.cache_ttl = cache_ttl
        self.refresh = refresh
        self.timeout = timeout
        self.api_base = api_base.rstrip("/")
        self.requests_made = 0
        self.cache_hits = 0
        self.rate_remaining: int | None = None
        self.rate_limit: int | None = None
        if proxy:
            handler = request.ProxyHandler({"http": proxy, "https": proxy})
            self.opener = request.build_opener(handler)
        else:
            # Default ProxyHandler reads HTTP(S)_PROXY from the environment.
            self.opener = request.build_opener()
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    # -- cache ---------------------------------------------------------
    def _cache_file(self, url: str) -> Path:
        return self.cache_dir / (hashlib.sha1(url.encode("utf-8")).hexdigest() + ".json")

    def _read_cache(self, url: str) -> Any | None:
        if self.refresh or self.cache_ttl <= 0:
            return None
        path = self._cache_file(url)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - float(payload.get("fetched_at", 0)) <= self.cache_ttl:
                self.cache_hits += 1
                return payload.get("data")
        except (OSError, ValueError, TypeError):
            return None
        return None

    def _write_cache(self, url: str, data: Any) -> None:
        try:
            path = self._cache_file(url)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"fetched_at": time.time(), "url": url, "data": data},
                                      ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass

    # -- HTTP ----------------------------------------------------------
    def get(self, path_or_url: str, params: dict[str, Any] | None = None,
            *, allow_404: bool = False) -> Any | None:
        if path_or_url.startswith("http://") or path_or_url.startswith("https://"):
            url = path_or_url
        else:
            url = self.api_base + "/" + path_or_url.lstrip("/")
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            url += ("&" if "?" in url else "?") + parse.urlencode(clean)

        cached = self._read_cache(url)
        if cached is not None:
            return cached

        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        last_error: Exception | None = None
        for attempt in range(3):
            req = request.Request(url, headers=headers, method="GET")
            try:
                with self.opener.open(req, timeout=self.timeout) as resp:
                    body = resp.read()
                    self.requests_made += 1
                    self._capture_rate(resp.headers)
                    data = json.loads(body.decode("utf-8")) if body else None
                    self._write_cache(url, data)
                    return data
            except error.HTTPError as exc:
                self.requests_made += 1
                status = exc.code
                body_text = ""
                try:
                    body_text = exc.read().decode("utf-8", errors="replace")
                except Exception:  # noqa: BLE001
                    pass
                try:
                    message = json.loads(body_text).get("message", "")
                except ValueError:
                    message = body_text[:200]
                if status == 404:
                    if allow_404:
                        return None
                    raise GithubError(f"GitHub 返回 404：找不到资源 {url}（{message or 'Not Found'}）。",
                                      status=404, hint="检查仓库地址/拼写，或确认它是公开仓库。") from None
                if status == 401:
                    raise GithubError("GitHub 认证失败（401）：Token 无效或已过期。", status=401,
                                      hint="更新 GITHUB_TOKEN，或运行 gh auth login 后重试。") from None
                if status in (403, 429):
                    reset = exc.headers.get("X-RateLimit-Reset") if exc.headers else None
                    remaining = exc.headers.get("X-RateLimit-Remaining") if exc.headers else None
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    lowered = (message or "").lower()
                    primary = remaining == "0" or "rate limit exceeded" in lowered
                    if status == 429 or (status == 403 and ("secondary rate limit" in lowered or retry_after)):
                        if attempt < 2:
                            time.sleep(min(float(retry_after or 2) * (attempt + 1), 10))
                            last_error = GithubError(f"GitHub 触发次级限流：{message}", status=status)
                            continue
                    if primary:
                        reset_text = "未知"
                        if reset:
                            try:
                                reset_text = datetime.fromtimestamp(int(reset), tz=timezone.utc).astimezone().strftime(
                                    "%Y-%m-%d %H:%M:%S %Z")
                            except (ValueError, OSError):
                                pass
                        mode = "已认证" if self.token else "匿名（60 次/小时）"
                        hint = ("等待额度重置，或换一个 Token / 登录 gh auth login。"
                                if self.token else
                                "匿名调用额度很小：请设置 GITHUB_TOKEN，或运行 gh auth login 后重试。")
                        raise GithubError(
                            f"GitHub API 额度已用尽（{mode}），重置时间约 {reset_text}。", status=403, hint=hint
                        ) from None
                    raise GithubError(f"GitHub 拒绝请求（{status}）：{message or 'Forbidden'}", status=status,
                                      hint="稍后重试；若持续失败请检查代理或 Token 权限。") from None
                if status >= 500 and attempt < 2:
                    last_error = GithubError(f"GitHub 服务端错误（{status}）", status=status)
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise GithubError(f"GitHub 请求失败（{status}）：{message or exc.reason}", status=status) from None
            except (error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(1.2 * (attempt + 1))
                    continue
        raise GithubError(f"无法连接 GitHub API：{last_error}",
                          hint="检查网络或代理（HTTPS_PROXY / --proxy），然后重试。")

    def _capture_rate(self, headers: Any) -> None:
        try:
            remaining = headers.get("X-RateLimit-Remaining")
            limit = headers.get("X-RateLimit-Limit")
            if remaining is not None:
                self.rate_remaining = int(remaining)
            if limit is not None:
                self.rate_limit = int(limit)
        except (TypeError, ValueError):
            pass


# ---------------------------------------------------------------------------
# Manifest parsing
# ---------------------------------------------------------------------------

def _dep_list(mapping: Any) -> list[dict[str, str]]:
    if not isinstance(mapping, dict):
        return []
    return [{"name": str(k), "version": str(v)} for k, v in sorted(mapping.items())]


def _parse_package_json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("package.json is not an object")
    scripts = data.get("scripts") if isinstance(data.get("scripts"), dict) else {}
    return {
        "name": data.get("name"),
        "version": data.get("version"),
        "description": data.get("description"),
        "license": data.get("license") if isinstance(data.get("license"), str) else None,
        "package_manager": data.get("packageManager"),
        "engines": data.get("engines") if isinstance(data.get("engines"), dict) else {},
        "workspaces": data.get("workspaces") if isinstance(data.get("workspaces"), (list, dict)) else None,
        "scripts": {str(k): str(v) for k, v in list(scripts.items())[:30]},
        "dependencies": _dep_list(data.get("dependencies")),
        "dev_dependencies": _dep_list(data.get("devDependencies")),
        "peer_dependencies": _dep_list(data.get("peerDependencies")),
        "optional_dependencies": _dep_list(data.get("optionalDependencies")),
    }


def _parse_pyproject(text: str) -> dict[str, Any]:
    data = tomllib.loads(text)
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    poetry = ((data.get("tool") or {}).get("poetry") or {}) if isinstance(data.get("tool"), dict) else {}
    if not isinstance(poetry, dict):
        poetry = {}
    deps = project.get("dependencies") if isinstance(project.get("dependencies"), list) else []
    opt = project.get("optional-dependencies") if isinstance(project.get("optional-dependencies"), dict) else {}
    poetry_deps = poetry.get("dependencies") if isinstance(poetry.get("dependencies"), dict) else {}
    build = data.get("build-system") if isinstance(data.get("build-system"), dict) else {}
    scripts = project.get("scripts") if isinstance(project.get("scripts"), dict) else {}
    return {
        "name": project.get("name") or poetry.get("name"),
        "version": project.get("version") or poetry.get("version"),
        "description": project.get("description") or poetry.get("description"),
        "requires_python": project.get("requires-python") or poetry.get("python"),
        "dependencies": [str(x) for x in deps][:60],
        "poetry_dependencies": _dep_list(poetry_deps)[:60],
        "optional_dependencies": {str(k): [str(x) for x in v][:30] for k, v in list(opt.items())[:15]
                                  if isinstance(v, list)},
        "scripts": {str(k): str(v) for k, v in list(scripts.items())[:20]},
        "build_backend": build.get("build-backend"),
        "build_requires": build.get("requires") if isinstance(build.get("requires"), list) else [],
    }


def _parse_cargo(text: str) -> dict[str, Any]:
    data = tomllib.loads(text)
    package = data.get("package") if isinstance(data.get("package"), dict) else {}
    workspace = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    deps = data.get("dependencies") if isinstance(data.get("dependencies"), dict) else {}
    dev_deps = data.get("dev-dependencies") if isinstance(data.get("dev-dependencies"), dict) else {}
    return {
        "name": package.get("name"),
        "version": package.get("version"),
        "edition": package.get("edition"),
        "rust_version": package.get("rust-version"),
        "description": package.get("description"),
        "dependencies": _dep_list({k: (v if isinstance(v, str) else v.get("version", "workspace/path") if isinstance(v, dict) else v)
                                   for k, v in deps.items()})[:60],
        "dev_dependencies": _dep_list({k: (v if isinstance(v, str) else "workspace/path")
                                       for k, v in dev_deps.items()})[:30],
        "workspace_members": workspace.get("members") if isinstance(workspace.get("members"), list) else [],
    }


def _parse_go_mod(text: str) -> dict[str, Any]:
    module = re.search(r"^\s*module\s+(\S+)", text, re.M)
    go_ver = re.search(r"^\s*go\s+(\S+)", text, re.M)
    requires: list[dict[str, str]] = []
    in_block = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("require ("):
            in_block = True
            continue
        if in_block and stripped == ")":
            in_block = False
            continue
        m = re.match(r"^(?:require\s+)?(\S+)\s+(v\S+)", stripped) if (in_block or stripped.startswith("require ")) else None
        if m:
            requires.append({"name": m.group(1), "version": m.group(2)})
    return {"module": module.group(1) if module else None, "go_version": go_ver.group(1) if go_ver else None,
            "requires": requires[:60]}


def parse_manifest(path: str, text: str) -> dict[str, Any]:
    """Best-effort structured parsing; raw excerpt is always kept by the caller."""
    name = Path(path).name.lower()
    try:
        if name == "package.json":
            return _parse_package_json(text)
        if name == "pyproject.toml":
            return _parse_pyproject(text)
        if name == "cargo.toml":
            return _parse_cargo(text)
        if name == "go.mod":
            return _parse_go_mod(text)
        if name == "composer.json":
            data = json.loads(text)
            return {"name": data.get("name"), "description": data.get("description"),
                    "require": _dep_list(data.get("require")), "require_dev": _dep_list(data.get("require-dev"))}
        if name == "requirements.txt" or name.startswith("requirements") and name.endswith(".txt"):
            reqs = [ln.strip() for ln in text.splitlines()
                    if ln.strip() and not ln.strip().startswith(("#", "-", "--"))]
            return {"requirements": reqs[:80]}
    except Exception as exc:  # noqa: BLE001 - malformed manifests should not kill collection
        return {"parse_error": str(exc)[:200]}
    return {}


# ---------------------------------------------------------------------------
# Manifest selection
# ---------------------------------------------------------------------------

PRIORITY_MANIFESTS = [
    "package.json", "pyproject.toml", "cargo.toml", "go.mod", "pom.xml", "build.gradle",
    "build.gradle.kts", "gemfile", "composer.json", "pubspec.yaml", "package.swift",
    "cmakelists.txt", "makefile", "dockerfile", "docker-compose.yml", "docker-compose.yaml",
    "compose.yml", "compose.yaml", "deno.json", "deno.jsonc", "tsconfig.json", "setup.py",
    "setup.cfg", "pipfile", "environment.yml", "flake.nix", "meson.build", "build.sbt",
    "mix.exs", "justfile", "taskfile.yml", "vite.config.ts", "next.config.js",
    "next.config.mjs", "next.config.ts", "tauri.conf.json", "bunfig.toml",
]
SKIP_MANIFEST_DIRS = ("node_modules/", "vendor/", "third_party/", "dist/", "build/", ".venv/",
                      "venv/", "site-packages/", "fixtures/", "examples/", "example/", "docs/",
                      "test/", "tests/", "__tests__/", "benchmarks/", "playground/")


def is_manifest_path(path: str) -> bool:
    lower = path.lower()
    base = lower.rsplit("/", 1)[-1]
    if base in PRIORITY_MANIFESTS:
        return True
    if base.startswith("dockerfile") and base.count(".") <= 1:
        return True
    if re.fullmatch(r"requirements[\w.-]*\.txt", base):
        return True
    if base.endswith((".csproj", ".fsproj", ".sln")):
        return True
    return False


def select_manifest_paths(tree_paths: list[str], limit: int = MAX_MANIFESTS) -> list[str]:
    """Pick root manifests first, then a few workspace manifests; skip vendored copies."""
    scored: list[tuple[int, int, str]] = []
    for path in tree_paths:
        lower = path.lower()
        if not is_manifest_path(path):
            continue
        # Root files have no "/" so names like build.gradle / requirements.txt are unaffected.
        if any(part in lower for part in SKIP_MANIFEST_DIRS):
            continue
        base = lower.rsplit("/", 1)[-1]
        depth = lower.count("/")
        if depth == 0:
            try:
                priority = PRIORITY_MANIFESTS.index(base)
            except ValueError:
                priority = 50
            scored.append((priority, depth, path))
        elif depth <= 2 and base in {"package.json", "pyproject.toml", "cargo.toml", "go.mod",
                                     "pom.xml", "build.gradle", "build.gradle.kts", "composer.json",
                                     "pubspec.yaml", "dockerfile", "docker-compose.yml", "compose.yml"}:
            if lower.split("/", 1)[0] in {"packages", "apps", "services", "crates", "libs", "modules",
                                          "cmd", "backend", "frontend", "server", "web", "api", "client"}:
                scored.append((60 + depth, depth, path))
    scored.sort(key=lambda t: (t[0], t[1], t[2]))
    # Avoid grabbing three identical Dockerfiles from nested examples; keep top N overall.
    picked: list[str] = []
    per_base: dict[str, int] = {}
    for _, _, path in scored:
        base = path.rsplit("/", 1)[-1].lower()
        if base in {"package.json", "pyproject.toml", "cargo.toml", "go.mod"}:
            cap = 4
        elif base.startswith("dockerfile") or base.startswith("compose") or base.startswith("docker-compose"):
            cap = 2
        else:
            cap = 1
        if per_base.get(base, 0) >= cap:
            continue
        per_base[base] = per_base.get(base, 0) + 1
        picked.append(path)
        if len(picked) >= limit:
            break
    return picked


def detect_ecosystems(paths: list[str]) -> list[str]:
    """Lightweight ecosystem/infrastructure hints derived from file paths."""
    lower = [p.lower() for p in paths]
    hints: list[str] = []

    def has(*needles: str) -> bool:
        return any(any(n in p for n in needles) for p in lower)

    def root_or_any(name: str) -> bool:
        return any(p == name or p.endswith("/" + name) for p in lower)

    if root_or_any("package.json"):
        if root_or_any("pnpm-lock.yaml") or root_or_any("pnpm-workspace.yaml"):
            hints.append("Node.js / pnpm")
        elif root_or_any("yarn.lock"):
            hints.append("Node.js / Yarn")
        elif root_or_any("bun.lockb") or root_or_any("bun.lock") or root_or_any("bunfig.toml"):
            hints.append("Node.js / Bun")
        else:
            hints.append("Node.js / npm")
        if has("tsconfig.json") or any(p.endswith((".ts", ".tsx", ".mts", ".cts")) for p in lower):
            hints.append("TypeScript")
    if root_or_any("pyproject.toml") or root_or_any("requirements.txt") or root_or_any("setup.py") or root_or_any("pipfile"):
        hints.append("Python")
    if root_or_any("cargo.toml"):
        hints.append("Rust / Cargo")
    if root_or_any("go.mod"):
        hints.append("Go Modules")
    if root_or_any("pom.xml"):
        hints.append("Java / Maven")
    if root_or_any("build.gradle") or root_or_any("build.gradle.kts"):
        hints.append("JVM / Gradle")
    if root_or_any("gemfile"):
        hints.append("Ruby / Bundler")
    if root_or_any("composer.json"):
        hints.append("PHP / Composer")
    if root_or_any("pubspec.yaml"):
        hints.append("Dart / Flutter")
    if root_or_any("package.swift"):
        hints.append("Swift Package Manager")
    if has(".csproj", ".fsproj", ".sln"):
        hints.append(".NET")
    if has("cmakelists.txt", ".cmake"):
        hints.append("CMake / C++")
    if any(p.startswith("dockerfile") or "/dockerfile" in p or "docker-compose" in p or p.endswith("compose.yml")
           or p.endswith("compose.yaml") for p in lower):
        hints.append("Docker")
    if has(".github/workflows/"):
        hints.append("GitHub Actions")
    if any(p.startswith(("k8s/", "kubernetes/", "helm/", "charts/", "deploy/", "manifests/")) for p in lower) or has("kustomization.yaml"):
        hints.append("Kubernetes / 云原生部署")
    if has(".tf", "terraform"):
        hints.append("Terraform")
    if root_or_any("flake.nix"):
        hints.append("Nix")
    if root_or_any("tauri.conf.json"):
        hints.append("Tauri")
    if root_or_any("electron-builder.yml") or root_or_any("electron-builder.json") or has("electron"):
        hints.append("Electron")
    if root_or_any("vercel.json"):
        hints.append("Vercel")
    if root_or_any("netlify.toml"):
        hints.append("Netlify")
    if root_or_any("wrangler.toml") or root_or_any("wrangler.jsonc"):
        hints.append("Cloudflare Workers")
    # De-duplicate while preserving order.
    return list(dict.fromkeys(hints))


# ---------------------------------------------------------------------------
# Data collection
# ---------------------------------------------------------------------------

def _iso(dt: datetime) -> str:
    return dt.astimezone().isoformat(timespec="seconds")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _safe(client: GithubClient, path: str, params: dict[str, Any] | None, warnings: list[str],
          label: str, default: Any) -> Any:
    try:
        result = client.get(path, params=params, allow_404=True)
        return default if result is None else result
    except GithubError as exc:
        warnings.append(f"{label} 获取失败：{exc}")
        return default


def search_repositories(client: GithubClient, query: str) -> list[dict[str, Any]]:
    """Search repos by name; fall back to a broad query if the name-scoped search is empty."""
    queries = []
    if any(ch.isspace() for ch in query):
        queries.append(f'"{query}" in:name')
    else:
        queries.append(f"{query} in:name")
    queries.append(query)
    for q in queries:
        data = client.get("/search/repositories", params={"q": q, "sort": "stars", "order": "desc", "per_page": 10})
        items = (data or {}).get("items") or []
        if items:
            return items
    return []


def collect_repo(raw_input: str, *, client: GithubClient, work_dir: Path) -> dict[str, Any]:
    started = time.time()
    parsed = parse_input(raw_input)
    warnings: list[str] = []
    candidates: list[dict[str, Any]] = []

    if parsed["type"] in ("url", "slug"):
        target = f"{parsed['owner']}/{parsed['repo']}"
        selection = {"method": "direct", "query": None, "confidence": "high",
                     "note": f"直接按输入定位到 {target}。", "candidates": []}
    else:
        query = parsed["query"]
        items = search_repositories(client, query)
        top, candidates, confidence, note = choose_candidate(items, query)
        target = top["full_name"]
        selection = {"method": "search", "query": query, "confidence": confidence,
                     "note": note, "candidates": candidates}
        if confidence == "low":
            warnings.append("按项目名匹配的置信度较低，建议确认候选仓库或改用 owner/repo。")

    repo_raw = client.get(f"/repos/{target}")
    canonical = repo_raw["full_name"]
    default_branch = repo_raw.get("default_branch") or "main"

    license_raw = repo_raw.get("license") or {}
    repo = {
        "full_name": canonical,
        "name": repo_raw.get("name"),
        "owner": (repo_raw.get("owner") or {}).get("login"),
        "owner_type": (repo_raw.get("owner") or {}).get("type"),
        "html_url": repo_raw.get("html_url"),
        "description": repo_raw.get("description"),
        "homepage": repo_raw.get("homepage") or "",
        "topics": repo_raw.get("topics") or [],
        "default_branch": default_branch,
        "language": repo_raw.get("language"),
        "license": {"spdx": license_raw.get("spdx_id") or "", "name": license_raw.get("name") or ""},
        "stars": int(repo_raw.get("stargazers_count") or 0),
        "forks": int(repo_raw.get("forks_count") or 0),
        "subscribers": int(repo_raw.get("subscribers_count") or 0),
        "open_issues_count": int(repo_raw.get("open_issues_count") or 0),
        "size_kb": int(repo_raw.get("size") or 0),
        "created_at": repo_raw.get("created_at"),
        "updated_at": repo_raw.get("updated_at"),
        "pushed_at": repo_raw.get("pushed_at"),
        "archived": bool(repo_raw.get("archived")),
        "disabled": bool(repo_raw.get("disabled")),
        "fork": bool(repo_raw.get("fork")),
        "is_template": bool(repo_raw.get("is_template")),
        "has_issues": bool(repo_raw.get("has_issues")),
        "has_discussions": bool(repo_raw.get("has_discussions")),
        "has_wiki": bool(repo_raw.get("has_wiki")),
        "has_pages": bool(repo_raw.get("has_pages")),
        "visibility": repo_raw.get("visibility"),
    }

    # Languages ---------------------------------------------------------
    languages_raw = _safe(client, f"/repos/{canonical}/languages", None, warnings, "语言占比", {})
    total_bytes = sum(int(v) for v in languages_raw.values() if isinstance(v, (int, float))) or 0
    languages = []
    for name, count in sorted(languages_raw.items(), key=lambda kv: -int(kv[1] or 0)):
        pct = round(int(count) * 100.0 / total_bytes, 2) if total_bytes else 0.0
        languages.append({"name": name, "bytes": int(count), "percent": pct})
    if total_bytes:
        diff = round(100.0 - sum(x["percent"] for x in languages), 2)
        if languages:
            languages[0]["percent"] = round(languages[0]["percent"] + diff, 2)

    # README ------------------------------------------------------------
    readme_raw = _safe(client, f"/repos/{canonical}/readme", None, warnings, "README", None)
    readme: dict[str, Any] = {"path": None, "text": "", "length": 0, "truncated": False}
    if isinstance(readme_raw, dict) and readme_raw.get("content"):
        try:
            text = base64.b64decode(readme_raw["content"]).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            text = ""
        readme = {"path": readme_raw.get("path") or "README", "text": text[:README_LIMIT],
                  "length": len(text), "truncated": len(text) > README_LIMIT}

    # File tree ---------------------------------------------------------
    tree_raw = _safe(client, f"/repos/{canonical}/git/trees/{parse.quote(default_branch, safe='')}",
                     {"recursive": "1"}, warnings, "文件树", {})
    tree_entries = tree_raw.get("tree") or []
    tree_paths = [str(e.get("path")) for e in tree_entries if e.get("type") == "blob" and e.get("path")]
    top_level: list[dict[str, str]] = []
    seen_top: set[str] = set()
    for entry in tree_entries:
        path = str(entry.get("path") or "")
        if not path or "/" in path:
            continue
        if path not in seen_top:
            seen_top.add(path)
            top_level.append({"name": path, "type": "dir" if entry.get("type") == "tree" else "file"})
    top_level.sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    top_level = top_level[:80]

    lower_paths = [p.lower() for p in tree_paths]
    basenames = {p.rsplit("/", 1)[-1] for p in lower_paths}
    community_files = {
        "readme": any(b.startswith("readme") for b in basenames),
        "license": any(b.startswith(("license", "licence", "copying")) for b in basenames),
        "contributing": any(b.startswith("contributing") for b in basenames),
        "code_of_conduct": any(b.startswith("code_of_conduct") or b.startswith("code-of-conduct") for b in basenames),
        "security": any(b.startswith("security") for b in basenames),
        "changelog": any(b.startswith(("changelog", "changes", "history", "releases")) for b in basenames),
        "issue_template": any(p.startswith(".github/issue_template") for p in lower_paths),
        "pull_request_template": any("pull_request_template" in p for p in lower_paths),
        "funding": any(p.startswith(".github/funding") for p in lower_paths),
        "workflows": any(p.startswith(".github/workflows/") and p.endswith((".yml", ".yaml")) for p in lower_paths),
        "docker": any(b == "dockerfile" or b.startswith("dockerfile.") or "docker-compose" in b or b in {"compose.yml", "compose.yaml"}
                      for b in basenames),
    }
    ci_workflows = [p for p in tree_paths if p.lower().startswith(".github/workflows/")
                    and p.lower().endswith((".yml", ".yaml"))][:15]
    infra_files = [p for p in tree_paths if re.search(
        r"(^|/)(dockerfile[^/]*|docker-compose[^/]*|compose\.ya?ml|.*\.tf|kustomization\.ya?ml|Chart\.yaml|"
        r"vercel\.json|netlify\.toml|fly\.toml|render\.yaml|wrangler\.(toml|jsonc)|Procfile)$",
        p, re.I)][:20]
    tree = {
        "total_entries": len(tree_entries),
        "blob_count": len(tree_paths),
        "truncated": bool(tree_raw.get("truncated")),
        "ci_workflows": ci_workflows,
        "infra_files": infra_files,
    }

    # Manifests ---------------------------------------------------------
    manifests: list[dict[str, Any]] = []
    selected = select_manifest_paths(tree_paths)
    size_by_path = {str(e.get("path")): int(e.get("size") or 0) for e in tree_entries if e.get("path")}
    for mpath in selected:
        if size_by_path.get(mpath, 0) > MAX_MANIFEST_BYTES:
            warnings.append(f"清单文件过大，已跳过：{mpath}")
            continue
        encoded_path = parse.quote(mpath, safe="/")
        content_raw = _safe(client, f"/repos/{canonical}/contents/{encoded_path}",
                            {"ref": default_branch}, warnings, f"清单 {mpath}", None)
        if not isinstance(content_raw, dict) or not content_raw.get("content"):
            continue
        try:
            text = base64.b64decode(content_raw["content"]).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        parsed_manifest = parse_manifest(mpath, text)
        manifests.append({
            "path": mpath,
            "kind": Path(mpath).name,
            "size": len(text.encode("utf-8")),
            "data": parsed_manifest,
            "excerpt": text[:EXCERPT_LIMIT],
        })
    ecosystem_hints = detect_ecosystems(tree_paths)

    # Contributors / releases / commits / issues ------------------------
    contributors_raw = _safe(client, f"/repos/{canonical}/contributors",
                             {"per_page": 30, "anon": "1"}, warnings, "贡献者", [])
    contributors: list[dict[str, Any]] = []
    if isinstance(contributors_raw, list):
        total_contrib = sum(int(c.get("contributions") or 0) for c in contributors_raw if isinstance(c, dict)) or 0
        for c in contributors_raw[:30]:
            if not isinstance(c, dict):
                continue
            contrib = int(c.get("contributions") or 0)
            contributors.append({
                "login": c.get("login") or c.get("name") or "anonymous",
                "contributions": contrib,
                "type": c.get("type") or ("Anonymous" if c.get("anon") else "User"),
                "share": round(contrib * 100.0 / total_contrib, 2) if total_contrib else 0.0,
            })

    releases_raw = _safe(client, f"/repos/{canonical}/releases", {"per_page": 8}, warnings, "Release", [])
    releases: list[dict[str, Any]] = []
    if isinstance(releases_raw, list):
        for r in releases_raw[:8]:
            if not isinstance(r, dict):
                continue
            releases.append({
                "tag": r.get("tag_name") or "",
                "name": r.get("name") or "",
                "published_at": r.get("published_at") or r.get("created_at"),
                "prerelease": bool(r.get("prerelease")),
                "html_url": r.get("html_url") or "",
                "body_excerpt": (r.get("body") or "")[:1500],
            })

    commits_raw = _safe(client, f"/repos/{canonical}/commits", {"per_page": 100}, warnings, "提交记录", [])
    recent_commits: list[dict[str, Any]] = []
    if isinstance(commits_raw, list):
        for c in commits_raw[:100]:
            if not isinstance(c, dict):
                continue
            commit = c.get("commit") or {}
            author = c.get("author") or {}
            committer = commit.get("committer") or {}
            author_info = commit.get("author") or {}
            recent_commits.append({
                "sha": str(c.get("sha") or "")[:7],
                "date": committer.get("date") or author_info.get("date"),
                "author": author.get("login") or author_info.get("name") or "unknown",
                "message": (commit.get("message") or "").splitlines()[0][:200],
            })

    now = datetime.now(timezone.utc)
    commit_dates = [d for d in (_parse_iso(c["date"]) for c in recent_commits) if d is not None]
    commit_stats = {
        "sample_size": len(recent_commits),
        "capped_at_100": len(recent_commits) >= 100,
        "latest_at": recent_commits[0]["date"] if recent_commits else None,
        "latest_message": recent_commits[0]["message"] if recent_commits else None,
        "latest_author": recent_commits[0]["author"] if recent_commits else None,
        "last_30_days": sum(1 for d in commit_dates if (now - d).total_seconds() <= 30 * 86400),
        "last_90_days": sum(1 for d in commit_dates if (now - d).total_seconds() <= 90 * 86400),
        "last_365_days": sum(1 for d in commit_dates if (now - d).total_seconds() <= 365 * 86400),
        "unique_authors": len({c["author"] for c in recent_commits if c["author"]}),
    }

    issue_counts: dict[str, Any] = {"open": None, "closed": None, "available": False}
    for key, qualifier in (("open", "is:open"), ("closed", "is:closed")):
        try:
            res = client.get("/search/issues", params={"q": f"repo:{canonical} is:issue {qualifier}", "per_page": 1})
            total = (res or {}).get("total_count")
            if isinstance(total, int):
                issue_counts[key] = total
        except GithubError as exc:
            warnings.append(f"Issue 计数（{qualifier}）获取失败：{exc}")
    issue_counts["available"] = isinstance(issue_counts["open"], int) and isinstance(issue_counts["closed"], int)

    issues_raw = _safe(client, f"/repos/{canonical}/issues",
                       {"state": "open", "sort": "updated", "direction": "desc", "per_page": 10},
                       warnings, "最近 Issue", [])
    recent_issues: list[dict[str, Any]] = []
    if isinstance(issues_raw, list):
        for it in issues_raw:
            if not isinstance(it, dict) or "pull_request" in it:
                continue
            recent_issues.append({
                "number": it.get("number"),
                "title": it.get("title") or "",
                "labels": [l.get("name") for l in (it.get("labels") or []) if isinstance(l, dict)][:5],
                "comments": int(it.get("comments") or 0),
                "created_at": it.get("created_at"),
                "updated_at": it.get("updated_at"),
                "html_url": it.get("html_url") or "",
            })
            if len(recent_issues) >= 6:
                break

    community_raw = _safe(client, f"/repos/{canonical}/community/profile", None, warnings, "社区健康档案", None)
    community = None
    if isinstance(community_raw, dict):
        files = community_raw.get("files") or {}
        community = {
            "health_percentage": community_raw.get("health_percentage"),
            "code_of_conduct": (community_raw.get("code_of_conduct") or {}).get("name") if isinstance(community_raw.get("code_of_conduct"), dict) else None,
            "files": {k: bool(v) for k, v in files.items()},
        }

    collected_at = datetime.now().astimezone()
    data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "collected_at": _iso(collected_at),
        "duration_ms": int((time.time() - started) * 1000),
        "input": parsed,
        "selection": selection,
        "repo": repo,
        "languages": languages,
        "stats": {
            "issues": issue_counts,
            "commits": commit_stats,
            "contributors_sampled": len(contributors),
            "releases_sampled": len(releases),
        },
        "top_level": top_level,
        "tree": tree,
        "community_files": community_files,
        "ecosystem_hints": ecosystem_hints,
        "manifests": manifests,
        "readme": readme,
        "contributors": contributors,
        "releases": releases,
        "recent_commits": recent_commits[:30],
        "recent_issues": recent_issues,
        "community": community,
        "api": {
            "authenticated": bool(client.token),
            "token_source": client.token_source,
            "requests_made": client.requests_made,
            "cache_hits": client.cache_hits,
            "rate_remaining": client.rate_remaining,
            "rate_limit": client.rate_limit,
        },
        "warnings": warnings,
    }

    work_dir.mkdir(parents=True, exist_ok=True)
    data_path = work_dir / "data.json"
    data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    readme_path = work_dir / "README.snapshot.md"
    readme_text = readme["text"] or "<!-- 该仓库没有可读取的 README -->\n"
    readme_path.write_text(readme_text, encoding="utf-8")
    return data


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def print_summary(data: dict[str, Any], data_path: Path, readme_path: Path) -> None:
    repo = data["repo"]
    sel = data["selection"]
    lang_text = "、".join(f"{x['name']} {x['percent']:.1f}%" for x in data["languages"][:4]) or "未知"
    rel = data["releases"][0]["tag"] if data["releases"] else "无"
    lic = repo["license"]["spdx"] or repo["license"]["name"] or "未声明"
    print("RepoLens 采集完成")
    print(f"  仓库：{repo['full_name']}  ({repo['html_url']})")
    print(f"  匹配：{sel['method']} / 置信度 {sel['confidence']} — {sel['note']}")
    if sel.get("candidates"):
        for c in sel["candidates"][:5]:
            print(f"    候选：{c['full_name']}  ★{c['stars']}  {c.get('language') or '-'}")
    print(f"  数据：★{repo['stars']}  Fork {repo['forks']}  贡献者样本 {data['stats']['contributors_sampled']}  "
          f"最新 Release {rel}  License {lic}")
    print(f"  语言：{lang_text}")
    print(f"  最近提交样本：{data['stats']['commits']['sample_size']} 条；"
          f"清单：{', '.join(m['path'] for m in data['manifests']) or '无'}")
    print(f"  API：{data['api']['requests_made']} 次请求，缓存命中 {data['api']['cache_hits']}，"
          f"认证 {data['api']['token_source']}，剩余额度 {data['api']['rate_remaining']}")
    if data["warnings"]:
        print("  警告：")
        for w in data["warnings"]:
            print(f"    - {w}")
    print(f"  数据文件：{data_path}")
    print(f"  README 快照：{readme_path}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="RepoLens: collect GitHub repository evidence into data.json + README snapshot."
    )
    parser.add_argument("target", help="GitHub URL, owner/repo, or project name")
    parser.add_argument("--out", help="Path for data.json (default: .cache/work/<owner>-<repo>/data.json)")
    parser.add_argument("--refresh", action="store_true", help="Ignore cached API responses")
    parser.add_argument("--cache-ttl", type=int, default=1800, help="API cache TTL in seconds (default 1800)")
    parser.add_argument("--timeout", type=int, default=30, help="HTTP timeout in seconds")
    parser.add_argument("--no-auth", action="store_true", help="Do not use any GitHub token")
    parser.add_argument("--proxy", help="Explicit HTTP(S) proxy URL, e.g. http://127.0.0.1:7890")
    parser.add_argument("--api-base", default=os.environ.get("GITHUB_API_URL", DEFAULT_API_BASE),
                        help="GitHub API base URL (default https://api.github.com)")
    parser.add_argument("--json", action="store_true", help="Print the collected data JSON to stdout")
    args = parser.parse_args(argv)

    load_env_file()
    if args.no_auth:
        token, token_source = None, "anonymous"
    else:
        token, token_source = discover_token()

    client = GithubClient(token=token, token_source=token_source, cache_dir=DEFAULT_CACHE_DIR,
                          cache_ttl=args.cache_ttl, refresh=args.refresh, timeout=args.timeout,
                          api_base=args.api_base, proxy=args.proxy)
    try:
        parsed = parse_input(args.target)
        # Use a temporary work dir keyed by input first; canonical repo name is known only after fetch.
        if args.out:
            data_path = Path(args.out).expanduser().resolve()
            work_dir = data_path.parent
        else:
            raw_key = parsed.get("normalized") or parsed.get("query") or args.target
            slug = re.sub(r"[^A-Za-z0-9._-]+", "-", raw_key).strip("-")[:60] or "repo"
            work_dir = DEFAULT_WORK_DIR / slug
            data_path = work_dir / "data.json"
        data = collect_repo(args.target, client=client, work_dir=work_dir)
        # If no explicit --out was given, also mirror the snapshot under the canonical repo name.
        if not args.out:
            canonical_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", data["repo"]["full_name"]).strip("-")
            canonical_dir = DEFAULT_WORK_DIR / canonical_slug
            if canonical_dir != work_dir:
                canonical_dir.mkdir(parents=True, exist_ok=True)
                (canonical_dir / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                (canonical_dir / "README.snapshot.md").write_text(data["readme"]["text"] or "<!-- 无 README -->\n", encoding="utf-8")
                work_dir, data_path = canonical_dir, canonical_dir / "data.json"
        readme_path = work_dir / "README.snapshot.md"
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print_summary(data, data_path, readme_path)
        return 0
    except GithubError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        if exc.hint:
            print(f"HINT: {exc.hint}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("ERROR: 已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())

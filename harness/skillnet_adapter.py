"""SkillNet adapters (zjunlp/SkillNet, PyPI `skillnet-ai`).

Two selection methods:
  * SkillNetSearchRouter: `SkillNetClient.search` over the public catalog, then
    `download`. Search results and downloaded skills are frozen in a cache so a
    rerun replays the same selection offline; skills mentioning forbidden terms
    (benchmark/answer leakage) are rejected and recorded.
  * SkillNetRouter: `SkillNetClient.route` over a local analysed corpus.

Routes a *public* task to skills of a frozen, locally analysed corpus with
`SkillNetClient.route`. No hosted-catalog search, no fallback to static
retrieval: a routing failure raises. Every call records a trace (query, selected
skills, usage, latency, index identity) so routing cost can be accounted for.

Offline preparation (run once, then freeze the corpus + index in git/LFS):
    skillnet analyze <corpus_dir> --output-dir <index_dir>
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .interfaces import Skill

# Only fields the benchmark already treats as public; never ground truth.
QUERY_FIELDS = ("task_type", "name", "endpoint", "natural_language_requirement", "version_note")
INDEX_FILES = ("graph.json", "embeddings.npz", "bm25.sqlite")


@dataclass(frozen=True)
class SkillNetConfig:
    corpus_dir: Path
    index_dir: Path
    k: int = 3
    backend: str | None = None          # claude | codex | dsh; None = SkillNet default
    trace_path: Path | None = None      # JSONL, append-only

    def __post_init__(self):
        if type(self.k) is not int or self.k < 1:
            raise ValueError("skillnet k must be a positive integer")
        if self.backend not in (None, "claude", "codex", "dsh"):
            raise ValueError("skillnet backend must be claude, codex or dsh")


def build_query(task: dict) -> str:
    if "ground_truth" in task:
        raise ValueError("Router received a non-public task")
    parts = []
    for key in QUERY_FIELDS:
        value = task.get(key)
        if value:
            parts.append(f"{key}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}")
    if not parts:
        raise ValueError("Public task has no routable fields")
    return "\n".join(parts)


def index_identity(index_dir: Path) -> dict:
    """Hash the frozen index files so each run records exactly what routed it."""
    files = {}
    for name in INDEX_FILES:
        path = index_dir / name
        if path.exists():
            files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    if not files:
        raise ValueError(f"No SkillNet index found in {index_dir}; run `skillnet analyze` first")
    return files


def _get(obj: Any, name: str, default=None):
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


class SkillNetRouter:
    """Callable for `SkillNetSkills(route)`; `client` is injectable for tests."""

    def __init__(self, config: SkillNetConfig, client: Any = None):
        self.config = config
        self.corpus = config.corpus_dir.resolve()
        if not self.corpus.is_dir():
            raise ValueError(f"SkillNet corpus does not exist: {config.corpus_dir}")
        self.identity = index_identity(config.index_dir)
        if client is None:
            try:
                from skillnet_ai import SkillNetClient
            except ImportError as error:
                raise ImportError("Install the SkillNet SDK: pip install skillnet-ai") from error
            client = SkillNetClient()
        self.client = client
        self.last_trace: dict | None = None

    def __call__(self, task: dict) -> list[Skill]:
        query = build_query(task)
        kwargs: dict[str, Any] = {"index_dir": str(self.config.index_dir), "k": self.config.k}
        if self.config.backend:
            kwargs["backend"] = self.config.backend
        started = time.monotonic()
        result = self.client.route(query, **kwargs)
        latency = time.monotonic() - started
        skills, selected = [], []
        for item in (_get(result, "skills") or [])[: self.config.k]:
            path = Path(_get(item, "path")).resolve()
            skill_file = path / "SKILL.md" if path.is_dir() else path
            if not skill_file.is_relative_to(self.corpus):
                raise ValueError(f"Routed skill is outside the frozen corpus: {skill_file}")
            name = _get(item, "name") or _get(item, "skill_id") or skill_file.parent.name
            skills.append(Skill(str(name), skill_file.read_text(encoding="utf-8"), str(skill_file)))
            selected.append({"skill_id": _get(item, "skill_id"), "name": str(name),
                             "reason": _get(item, "reason"),
                             "sha256": hashlib.sha256(skill_file.read_bytes()).hexdigest()})
        usage = _get(result, "usage")
        self.last_trace = {
            "task_id": task.get("task_id"), "query": query, "k": self.config.k,
            "backend": self.config.backend, "index_sha256": self.identity,
            "selected": selected, "usage": usage if isinstance(usage, (dict, type(None))) else str(usage),
            "latency_seconds": round(latency, 3),
        }
        if self.config.trace_path:
            self.config.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.config.trace_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(self.last_trace, ensure_ascii=False) + "\n")
        return skills


# ---------------------------------------------------------------- search ----
DEFAULT_FORBIDDEN = ("vampi", "vampiformal", "patchedpasswordowneronly", "passwordowneronly")


@dataclass(frozen=True)
class SkillNetSearchConfig:
    cache_dir: Path                      # frozen searches + downloaded skills
    k: int = 3
    mode: str = "keyword"                # keyword | vector
    candidates: int = 10                 # fetched from search before filtering
    min_stars: int = 0
    forbidden_terms: tuple[str, ...] = DEFAULT_FORBIDDEN
    trace_path: Path | None = None

    def __post_init__(self):
        if type(self.k) is not int or self.k < 1 or type(self.candidates) is not int or self.candidates < self.k:
            raise ValueError("skillnet search needs positive k and candidates >= k")
        if self.mode not in ("keyword", "vector"):
            raise ValueError("skillnet search mode must be keyword or vector")


def search_query(task: dict) -> str:
    if "ground_truth" in task:
        raise ValueError("Router received a non-public task")
    text = task.get("natural_language_requirement") or task.get("name")
    if not text:
        raise ValueError("Public task has no routable fields")
    return "Lean 4 proof " + " ".join(str(text).split())[:300]


class SkillNetSearchRouter:
    """Callable for `SkillNetSkills(route)`; `client` is injectable for tests."""

    def __init__(self, config: SkillNetSearchConfig, client: Any = None):
        self.config = config
        self.cache = config.cache_dir.resolve()
        (self.cache / "searches").mkdir(parents=True, exist_ok=True)
        (self.cache / "skills").mkdir(parents=True, exist_ok=True)
        if client is None:
            try:
                from skillnet_ai import SkillNetClient
            except ImportError as error:
                raise ImportError("Install the SkillNet SDK: pip install -r harness/requirements-skillnet.txt") from error
            client = SkillNetClient()
        self.client = client
        self.last_trace: dict | None = None

    def _search(self, query: str) -> tuple[list[dict], bool]:
        c = self.config
        key = hashlib.sha256(json.dumps([query, c.mode, c.candidates, c.min_stars]).encode()).hexdigest()[:24]
        frozen = self.cache / "searches" / f"{key}.json"
        if frozen.is_file():
            return json.loads(frozen.read_text(encoding="utf-8")), True
        found = self.client.search(q=query, mode=c.mode, limit=c.candidates, min_stars=c.min_stars)
        rows = [{"skill_name": _get(r, "skill_name"), "skill_url": _get(r, "skill_url"),
                 "stars": _get(r, "stars"), "repo_name": _get(r, "repo_name")} for r in found]
        frozen.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        return rows, False

    def _fetch(self, url: str) -> tuple[Path, bool]:
        # skill_url is pinned to a commit, so its hash identifies exact content.
        target = self.cache / "skills" / hashlib.sha256(url.encode()).hexdigest()[:24]
        cached = (target / "SKILL.md").is_file()
        if not cached:
            target.mkdir(parents=True, exist_ok=True)
            downloaded = Path(self.client.download(url=url, target_dir=str(target)))
            skill_dir = downloaded if (downloaded / "SKILL.md").is_file() else target
            if not (skill_dir / "SKILL.md").is_file():
                raise ValueError(f"Downloaded skill has no SKILL.md: {url}")
            if skill_dir != target:
                # Flatten so the cache entry is always <target>/SKILL.md.
                import shutil
                shutil.copytree(skill_dir, target, dirs_exist_ok=True)
        return target / "SKILL.md", cached

    def __call__(self, task: dict) -> list[Skill]:
        query = search_query(task)
        started = time.monotonic()
        rows, search_cached = self._search(query)
        skills, selected, rejected = [], [], []
        for row in rows:
            if len(skills) == self.config.k:
                break
            url = row.get("skill_url")
            if not url:
                continue
            path, cached = self._fetch(url)
            content = path.read_text(encoding="utf-8")
            hit = next((t for t in self.config.forbidden_terms if t.lower() in content.lower()), None)
            if hit:
                rejected.append({"skill_url": url, "reason": f"forbidden term: {hit}"})
                continue
            skills.append(Skill(str(row["skill_name"]), content, str(path)))
            selected.append({"name": row["skill_name"], "skill_url": url, "stars": row.get("stars"),
                             "repo": row.get("repo_name"), "cached": cached,
                             "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        self.last_trace = {
            "method": "search", "task_id": task.get("task_id"), "query": query,
            "mode": self.config.mode, "k": self.config.k, "search_cached": search_cached,
            "selected": selected, "rejected": rejected, "usage": None,
            "latency_seconds": round(time.monotonic() - started, 3),
        }
        if self.config.trace_path:
            self.config.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.config.trace_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(self.last_trace, ensure_ascii=False) + "\n")
        return skills

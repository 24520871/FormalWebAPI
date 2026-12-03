"""SkillNet routing adapter (zjunlp/SkillNet, PyPI `skillnet-ai`).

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

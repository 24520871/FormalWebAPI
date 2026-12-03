"""Skill injection interface. Static skills are frozen inputs, not training data."""
from pathlib import Path
from typing import Callable

from .interfaces import Skill


class NoSkills:
    mode = "none"

    def select(self, task: dict) -> list[Skill]:
        return []


class StaticSkills:
    """Inject an explicit, fixed list of SKILL.md files in caller-specified order."""
    mode = "static"

    def __init__(self, paths: list[Path]):
        if not paths:
            raise ValueError("Static mode requires at least one --skill path")
        self.paths = paths

    def select(self, task: dict) -> list[Skill]:
        return [Skill(path.parent.name, path.read_text(encoding="utf-8"), str(path.resolve()))
                for path in self.paths]


class SkillNetSkills:
    """Injection point for SkillNet routing; no simulated SkillNet fallback.

    The adapter owns corpus validation, frozen index identity, selection traces,
    and routing cost. It receives only the public task, not ground truth.
    """
    mode = "skillnet"

    def __init__(self, route: Callable[[dict], list[Skill]]):
        self.route = route

    def select(self, task: dict) -> list[Skill]:
        return self.route(task)

    @property
    def trace(self) -> dict | None:
        """Routing trace of the latest select(), if the router records one."""
        return getattr(self.route, "last_trace", None)

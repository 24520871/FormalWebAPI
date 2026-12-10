"""Experiment contracts; model hosting is separate from agent orchestration."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

SDK_VERSION = "0.2.2rc2"


@dataclass(frozen=True)
class Endpoint:
    model: str
    base_url: str
    api_key_env: str = "WEBAPI_MODEL_API_KEY"
    context_window: int = 32768
    reasoning_effort: str | None = None
    connect_attempt_timeout_ms: int | None = None

    def __post_init__(self):
        url = urlsplit(self.base_url)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise ValueError("endpoint.base_url must be an HTTP(S) URL")
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("Put credentials in api_key_env, not in the endpoint URL")
        if not self.model.strip() or not self.api_key_env.isidentifier():
            raise ValueError("Provide a model ID and a valid API-key environment variable name")
        if type(self.context_window) is not int or self.context_window <= 0:
            raise ValueError("endpoint.context_window must be a positive integer")
        if self.connect_attempt_timeout_ms is not None and (
            type(self.connect_attempt_timeout_ms) is not int
            or not 10 <= self.connect_attempt_timeout_ms <= 2147483647
        ):
            raise ValueError("endpoint.connect_attempt_timeout_ms must be an integer from 10 to 2147483647")
        if self.reasoning_effort is not None and self.reasoning_effort not in (
            "none", "minimal", "low", "medium", "high", "xhigh", "max",
        ):
            raise ValueError("endpoint.reasoning_effort must be a supported effort string")


@dataclass(frozen=True)
class Budget:
    """Hard wall-clock deadline per trajectory; SDK output cap per LLM request.

    max_output_tokens is NOT an aggregate input/output token budget.
    """
    wall_seconds: float = 120.0
    max_output_tokens: int = 4096

    def __post_init__(self):
        if isinstance(self.wall_seconds, bool) or not math.isfinite(self.wall_seconds) or self.wall_seconds <= 0:
            raise ValueError("budget.wall_seconds must be finite and positive")
        if type(self.max_output_tokens) is not int or self.max_output_tokens <= 0:
            raise ValueError("budget.max_output_tokens must be a positive integer")


@dataclass(frozen=True)
class Settings:
    endpoint: Endpoint
    budget: Budget = field(default_factory=Budget)
    output_dir: str = "results/raw_outputs/harness"


@dataclass(frozen=True)
class Skill:
    """One selected, approved skill; content is snapshotted into the run."""
    name: str
    content: str
    source: str


class SkillProvider(Protocol):
    """Implementations must not use evaluator answers or held-out outcomes."""
    mode: str

    def select(self, task: dict) -> list[Skill]: ...


@dataclass(frozen=True)
class PreparedRun:
    directory: Path
    workspace: Path
    session_id: str
    manifest: dict


class AgentRunner(Protocol):
    def run(self, prepared: PreparedRun, settings: Settings) -> dict: ...


def settings_dict(settings: Settings) -> dict:
    # Only the credential environment variable's name is serialized.
    return asdict(settings)

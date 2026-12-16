"""SRCFA host configuration; the existing endpoint contract stays authoritative."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .schemas import NonnegativeInt, PositiveInt, Record, Versioned
from .serialization import load_yaml
from .vampi.contracts import DatasetOptions

ROOT = Path(__file__).resolve().parents[1]


class LoopConfig(Record):
    max_repair_rounds: NonnegativeInt = 5
    max_model_calls: PositiveInt = 6
    max_total_input_tokens: PositiveInt = 98304
    max_total_output_tokens: PositiveInt = 24576
    max_no_progress_rounds: PositiveInt = 2
    stop_on_no_progress: bool = True
    wall_timeout_s: Annotated[float, Field(gt=0)] = 1800.0


class ModelOptions(Record):
    provider: Literal["openrouter"] = "openrouter"
    reasoning_enabled: bool = True
    temperature: Annotated[float, Field(ge=0, le=2)] = 0.2


class NvidiaOptions(Record):
    provider: Literal["nvidia"] = "nvidia"
    reasoning_effort: Literal["low", "medium", "high"] = "high"
    temperature: Annotated[float, Field(ge=0, le=2)] = 0.5
    top_p: Annotated[float, Field(gt=0, le=1)] = 1.0
    frequency_penalty: Annotated[float, Field(ge=-2, le=2)] = 0.0
    presence_penalty: Annotated[float, Field(ge=-2, le=2)] = 0.0
    stream: Literal[True] = True


class OpenAICompatibleOptions(Record):
    provider: Literal["openai_compatible"] = "openai_compatible"
    response_model: Annotated[str, Field(min_length=1, max_length=256)] | None = None
    max_response_bytes: Annotated[PositiveInt, Field(le=67_108_864)] = 16_777_216
    temperature: Annotated[float, Field(ge=0, le=2)] = 0.2
    top_p: Annotated[float, Field(gt=0, le=1)] | None = None
    enable_thinking: bool | None = None
    medium_effort: bool | None = None
    force_nonempty_content: bool | None = None
    stream: Literal[True] = True


class VerifierConfig(Record):
    build_timeout_s: Annotated[float, Field(gt=0)] = 120.0
    case_timeout_s: Annotated[float, Field(gt=0)] = 5.0
    fixed_dev_cases: PositiveInt = Field(default=32, le=512)
    adaptive_case_budget: NonnegativeInt = Field(default=32, le=512)
    max_counterexamples_per_feedback: PositiveInt = Field(default=8, le=32)
    shrink_executions: NonnegativeInt = Field(default=16, le=128)


class Config(Versioned):
    dataset: Literal["pure", "vampi"] = "pure"
    vampi: DatasetOptions = DatasetOptions()
    output_dir: str = "results/raw_outputs/srcfa"
    runtime_lock: str = "sandbox/runtime-lock.json"
    endpoint_config: str | None = None
    model_revision: str | None = None
    allow_unpinned_model: bool = False
    model_options: Annotated[ModelOptions | NvidiaOptions | OpenAICompatibleOptions, Field(discriminator="provider")] = ModelOptions()
    seed: NonnegativeInt = 11
    loop: LoopConfig = LoopConfig()
    verifier: VerifierConfig = VerifierConfig()
    target_assurance: Literal["empirical"] = "empirical"

    @model_validator(mode="after")
    def endpoint_identity(self):
        if self.model_revision and not self.endpoint_config:
            raise ValueError("model revision requires an endpoint config")
        if self.endpoint_config and not self.model_revision and not self.allow_unpinned_model:
            raise ValueError("model revision is required unless unpinned development is explicitly enabled")
        if any(value is not None and not value.strip() for value in (self.endpoint_config, self.model_revision)):
            raise ValueError("model fields must be nonempty or null")
        for value in (self.output_dir, self.runtime_lock, self.endpoint_config):
            if value is not None and (not value or "\x00" in value):
                raise ValueError("configuration path must be nonempty without null characters")
        return self

    def repository_path(self, value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else ROOT / path


def load_config(path: Path) -> Config:
    return Config.model_validate(load_yaml(path))

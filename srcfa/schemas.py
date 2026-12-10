"""Strict, immutable host/worker/model contracts. No code is executed here."""
from __future__ import annotations

import re
from typing import Annotated, Literal, TypeVar, Union

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictInt, field_validator, model_validator

T = TypeVar("T")
SequenceOf = Annotated[tuple[T, ...], BeforeValidator(lambda v: tuple(v) if type(v) is list else v)]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,127}$")]
PositiveInt = Annotated[StrictInt, Field(gt=0)]
NonnegativeInt = Annotated[StrictInt, Field(ge=0)]
ScalarType = Literal["Int", "Bool", "String"]


def safe_relative(value: str) -> str:
    if (not value or len(value.encode("utf-8")) > 512 or value.startswith("/")
            or "\\" in value or "\x00" in value
            or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ValueError("expected a canonical relative path without traversal")
    return value


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


class Versioned(Record):
    schema_version: Annotated[StrictInt, Field(ge=1, le=1)]


class Source(Record):
    language: Literal["python"]
    entrypoint: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
    files: SequenceOf[str] = Field(min_length=1, max_length=32)

    @field_validator("files")
    @classmethod
    def paths(cls, value):
        for name in value:
            safe_relative(name)
        if len(set(value)) != len(value):
            raise ValueError("duplicate source paths")
        if any(not name.endswith(".py") for name in value):
            raise ValueError("source files must be Python files")
        return value


class Domain(Record):
    kind: Literal["typed_unbounded"]
    arguments: SequenceOf[Literal["python_exact_int", "python_exact_bool", "python_exact_str"]]


class Interface(Record):
    lean_name: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*$")]
    input_types: SequenceOf[ScalarType] = Field(max_length=32)
    output_type: ScalarType
    domain: Domain
    semantics: Literal["pure_total_function"]
    codec: Literal["typed_json_v1"]

    @model_validator(mode="after")
    def exact_domain(self):
        names = {"Int": "python_exact_int", "Bool": "python_exact_bool", "String": "python_exact_str"}
        if tuple(names[t] for t in self.input_types) != self.domain.arguments:
            raise ValueError("domain arguments must match the declared interface exactly")
        return self


class Validation(Record):
    required_observables: SequenceOf[Literal["return_value"]] = Field(min_length=1, max_length=1)
    require_all_declared_obligations: bool
    mandatory_branch_coverage: Annotated[float, Field(ge=0, le=1)]
    target_assurance: Literal["empirical"]
    proof_specification: Identifier | None = None
    max_input_bytes: PositiveInt = Field(le=1_048_576)
    max_output_bytes: PositiveInt = Field(le=1_048_576)


class FormalizationTask(Versioned):
    id: Identifier
    source: Source
    interface: Interface
    validation: Validation
    fixtures: str = "fixtures.jsonl"

    @field_validator("fixtures")
    @classmethod
    def fixture_path(cls, value):
        return safe_relative(value)


class TypedValue(Record):
    """Canonical tagged values; integer digits never pass through a JSON number.

    Container codecs are defined here for protocol round trips. Task manifests
    deliberately admit only scalar interfaces until runtime adapters exist.
    """
    type: Literal["Int", "Bool", "String", "List", "Tuple", "Option"]
    value: Union[str, bool, SequenceOf["TypedValue"], "TypedValue", None]

    @model_validator(mode="after")
    def canonical(self):
        v = self.value
        valid = False
        if self.type == "Int":
            valid = type(v) is str and len(v) <= 4096 and re.fullmatch(r"(?:0|-[1-9][0-9]*|[1-9][0-9]*)", v) is not None
        elif self.type == "Bool":
            valid = type(v) is bool
        elif self.type == "String":
            valid = type(v) is str and not any(0xD800 <= ord(c) <= 0xDFFF for c in v)
        elif self.type in ("List", "Tuple"):
            valid = type(v) is tuple
        elif self.type == "Option":
            valid = v is None or isinstance(v, TypedValue)
        if not valid:
            raise ValueError(f"invalid canonical {self.type} value")
        return self


class InputCase(Versioned):
    case_id: Identifier
    args: SequenceOf[TypedValue] = Field(max_length=32)


class ReturnOutcome(Record):
    kind: Literal["RETURN"]
    value: TypedValue


ExecutionStatus = Literal["OK", "DOMAIN_REJECTED", "TIMEOUT", "RESOURCE_LIMIT", "CRASH",
                          "PROTOCOL_ERROR", "INFRA_ERROR", "UNSUPPORTED"]


class ExecutionResult(Versioned):
    case_id: Identifier
    status: ExecutionStatus
    outcome: ReturnOutcome | None = None
    diagnostic: Annotated[str, Field(max_length=8192)] | None = None

    @model_validator(mode="after")
    def evidence(self):
        if (self.status == "OK") != (self.outcome is not None):
            raise ValueError("only OK executions must carry an outcome")
        return self


class ImplementationProposal(Versioned):
    kind: Literal["implementation"]
    base_candidate_id: Digest | None
    lean_body: Annotated[str, Field(min_length=1, max_length=65536)]
    diagnosis: Annotated[str, Field(max_length=4096)] = ""


class ProofProposal(Versioned):
    kind: Literal["proof"]
    base_candidate_id: Digest
    proof_body: Annotated[str, Field(min_length=1, max_length=65536)]
    diagnosis: Annotated[str, Field(max_length=4096)] = ""


class Candidate(Versioned):
    candidate_id: Digest
    parent_id: Digest | None
    task_digest: Digest
    source_digest: Digest
    implementation_digest: Digest
    toolchain_digest: Digest
    template_digest: Digest
    model_revision: Annotated[str, Field(min_length=1, max_length=256)]
    prompt_version: Identifier
    iteration: NonnegativeInt
    creation_mode: Literal["translation", "repair"]
    artifact: str

    @field_validator("artifact")
    @classmethod
    def artifact_path(cls, value):
        return safe_relative(value)

    @model_validator(mode="after")
    def lineage(self):
        if (self.creation_mode == "translation") != (self.parent_id is None):
            raise ValueError("repair requires a parent; initial translation cannot have one")
        return self


class CheckResult(Record):
    status: Literal["PASS", "FAIL", "POLICY_REJECTED", "TIMEOUT", "INFRA_ERROR", "UNSUPPORTED", "NOT_RUN"]
    diagnostics: SequenceOf[str] = ()


class SemanticResult(Record):
    status: Literal["PASS", "FAIL", "NOT_RUN", "UNSUPPORTED", "INFRA_ERROR"]
    planned: NonnegativeInt
    executed: NonnegativeInt
    matched: NonnegativeInt
    mismatched: NonnegativeInt
    unresolved: NonnegativeInt

    @model_validator(mode="after")
    def counts(self):
        if self.executed != self.matched + self.mismatched + self.unresolved or self.executed > self.planned:
            raise ValueError("inconsistent semantic counts")
        if self.status == "PASS" and (not self.planned or self.matched != self.planned):
            raise ValueError("PASS requires all planned cases to match with no unresolved evidence")
        if self.status == "NOT_RUN" and self.executed:
            raise ValueError("NOT_RUN cannot have executions")
        return self



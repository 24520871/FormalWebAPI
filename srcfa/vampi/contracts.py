"""Dataset contracts and evidence-preserving, type-sensitive JSON comparison."""
from __future__ import annotations

from typing import Annotated, Literal
from pydantic import Field, model_validator

from ..schemas import Record, Versioned, SequenceOf

CRITERIA = (
    "syntactic_correctness", "type_compatibility", "translation_completeness",
    "semantic_equivalence", "behavioral_coverage", "state_transition_equivalence",
    "exception_equivalence", "formal_equivalence", "formal_correctness", "regression_preservation",
)


class DatasetOptions(Record):
    endpoints: SequenceOf[str] = ()  # Empty means all entries in the pinned manifest.
    modes: SequenceOf[Literal[0, 1]] = (0, 1)
    wheel_lock: str = "sandbox/vampi-wheels.lock.json"
    skill: str = "skills/srcfa-lean-evaluation/SKILL.md"
    manifest: str = "benchmarks/vampi/data/processed/vampi/manifest.json"
    branch_threshold: Annotated[float, Field(ge=0, le=1)] = 1.0
    require_evaluation_before_next_endpoint: bool = False

    @model_validator(mode="after")
    def unique(self):
        if not self.modes or len(set(self.modes)) != len(self.modes) or len(set(self.endpoints)) != len(self.endpoints):
            raise ValueError("dataset selections must be unique and modes nonempty")
        return self


class Proposal(Versioned):
    kind: Literal["implementation"]
    base_candidate_id: str | None
    lean_body: Annotated[str, Field(min_length=1, max_length=65536)]
    diagnosis: Annotated[str, Field(max_length=4096)] = ""


def difference(expected, actual, path=""):
    """Exact JSON types, dictionary order immaterial, list order significant."""
    if type(expected) is not type(actual):
        return {"pointer": path or "/", "kind": "TYPE_MISMATCH", "expected": expected, "actual": actual}
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            return {"pointer": path or "/", "kind": "MISSING_FIELD", "expected": expected, "actual": actual}
        for key in sorted(expected):
            found = difference(expected[key], actual[key], path + "/" + key.replace("~", "~0").replace("/", "~1"))
            if found:
                return found
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            return {"pointer": path or "/", "kind": "LENGTH_MISMATCH", "expected": expected, "actual": actual}
        for index, (left, right) in enumerate(zip(expected, actual)):
            found = difference(left, right, path + "/" + str(index))
            if found:
                return found
    elif expected != actual:
        return {"pointer": path or "/", "kind": "VALUE_MISMATCH", "expected": expected, "actual": actual}
    return None


def metric(status, numerator=0, denominator=0, *, reason=None, evidence=()):
    return {"status": status, "numerator": numerator, "denominator": denominator,
            "score": numerator / denominator if denominator else None,
            "reason": reason, "evidence": list(evidence)}

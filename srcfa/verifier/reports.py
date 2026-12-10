"""Complete translation evidence; acceptance is validated structurally as well."""
from __future__ import annotations

from typing import Literal

from pydantic import model_validator

from ..schemas import (CheckResult, Digest, ExecutionResult, Identifier, InputCase, NonnegativeInt,
                       Record, ReturnOutcome, SemanticResult, SequenceOf, Versioned)
from ..executors.protocol import ExecutionEvidence
from ..testing.comparator import compare


class CaseEvidence(Versioned):
    input: InputCase
    reference: ExecutionEvidence
    actual: ExecutionResult | None
    comparison: Literal["MATCH", "RETURN_MISMATCH", "TYPE_MISMATCH", "SOURCE_UNRESOLVED", "TARGET_UNRESOLVED",
                        "PROTOCOL_ERROR", "TARGET_TIMEOUT", "TARGET_CRASH", "TARGET_RESOURCE_LIMIT", "INFRA_ERROR"]
    confirmed: bool
    reference_cached: bool
    pointer: str | None = None

    @model_validator(mode="after")
    def result_consistency(self):
        if self.reference.result.case_id != self.input.case_id or (self.actual and self.actual.case_id != self.input.case_id):
            raise ValueError("evidence must refer to the requested case")
        computed = compare(self.reference.result, self.actual).code
        if self.comparison != computed and not (self.comparison == "TARGET_UNRESOLVED" and not self.confirmed):
            raise ValueError("comparison disagrees with the typed execution evidence")
        if self.confirmed and self.comparison not in ("MATCH", "RETURN_MISMATCH", "TYPE_MISMATCH"):
            raise ValueError("unresolved outcomes cannot be confirmed")
        return self


class Counterexample(Versioned):
    id: Identifier
    candidate_id: Digest
    source_digest: Digest
    input: InputCase
    expected: ReturnOutcome
    actual: ReturnOutcome
    category: Literal["RETURN_MISMATCH", "TYPE_MISMATCH"]
    seed: NonnegativeInt
    original_case_id: Identifier
    shrink_history: SequenceOf[InputCase] = ()
    source_location: None = None
    suspected_target_location: None = None

    @model_validator(mode="after")
    def observed_mismatch(self):
        if self.expected == self.actual:
            raise ValueError("a matching outcome is not a counterexample")
        different_type = self.expected.value.type != self.actual.value.type
        if different_type != (self.category == "TYPE_MISMATCH"):
            raise ValueError("mismatch category disagrees with typed outcomes")
        return self


class CoverageResult(Record):
    status: Literal["PASS", "FAIL", "NOT_RUN"]
    source_branches_hit: NonnegativeInt
    source_branches_total: NonnegativeInt
    unhit: SequenceOf[Identifier]
    method: Literal["original_python_line_arcs_v1"] = "original_python_line_arcs_v1"

    @model_validator(mode="after")
    def counts(self):
        if self.source_branches_hit > self.source_branches_total or len(self.unhit) != self.source_branches_total - self.source_branches_hit:
            raise ValueError("inconsistent branch coverage denominator")
        return self


class Obligation(Record):
    id: Identifier
    kind: Literal["BRANCH", "SIGNED_DOMAIN", "LARGE_INTEGER", "BOUNDARY", "BOOLEAN_COMBINATION"]
    predicate: str
    status: Literal["SATISFIED_ON_TESTS", "VIOLATED", "UNTESTED", "UNKNOWN", "UNSUPPORTED"]
    required: bool = True
    validation_method: Literal["differential_tests"] = "differential_tests"
    evidence: SequenceOf[Identifier]


class TranslationReport(Versioned):
    task_id: Identifier
    candidate_id: Digest
    source_digest: Digest
    task_digest: Digest
    phase: Literal["TRANSLATION"] = "TRANSLATION"
    status: Literal["REPAIR_REQUIRED", "DEV_PASS", "ACCEPTED_EMPIRICAL", "INVALID", "INFRA_ERROR", "UNSUPPORTED"]
    syntax: CheckResult
    interface: CheckResult
    audit: CheckResult
    semantic: SemanticResult
    cases: SequenceOf[CaseEvidence]
    coverage: CoverageResult
    obligations: SequenceOf[Obligation]
    counterexamples: SequenceOf[Counterexample]
    corpus_digest: Digest
    seed: NonnegativeInt
    adaptive_complete: bool
    formal: CheckResult = CheckResult(status="NOT_RUN")
    symbolic: CheckResult = CheckResult(status="NOT_RUN")
    assurance: Literal["NONE", "EMPIRICAL"] = "NONE"
    limitations: SequenceOf[str]

    @model_validator(mode="after")
    def acceptance(self):
        if self.semantic.executed != len(self.cases):
            raise ValueError("semantic count must account for each case evidence")
        matches = sum(c.comparison == "MATCH" and c.confirmed for c in self.cases)
        mismatches = sum(c.comparison in ("RETURN_MISMATCH", "TYPE_MISMATCH") and c.confirmed for c in self.cases)
        if (self.semantic.matched, self.semantic.mismatched, self.semantic.unresolved) != (matches, mismatches, len(self.cases) - matches - mismatches):
            raise ValueError("semantic counts disagree with the individual outcomes")
        if self.status in ("DEV_PASS", "ACCEPTED_EMPIRICAL"):
            if any(c.status != "PASS" for c in (self.syntax, self.interface, self.audit)) or self.semantic.status != "PASS" or self.coverage.status != "PASS":
                raise ValueError("acceptance requires complete independent evidence")
            if any(o.required and o.status != "SATISFIED_ON_TESTS" for o in self.obligations):
                raise ValueError("mandatory obligations remain unresolved")
            if any(c.comparison != "MATCH" or not c.confirmed for c in self.cases):
                raise ValueError("acceptance cannot hide unresolved cases")
            if self.counterexamples:
                raise ValueError("known mismatches cannot be accepted")
        if (self.status == "ACCEPTED_EMPIRICAL") != (self.assurance == "EMPIRICAL"):
            raise ValueError("empirical assurance is available only after the acceptance gate")
        if self.status == "ACCEPTED_EMPIRICAL" and not self.adaptive_complete:
            raise ValueError("adaptive search is missing")
        return self

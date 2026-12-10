"""Differential evidence, mismatch replay/shrinking and deterministic gate."""
from __future__ import annotations

from harness.progress import emit
from ..executors.protocol import ExecutionEvidence
from ..schemas import ExecutionResult, SemanticResult
from ..serialization import canonical_bytes, digest
from ..storage.artifacts import write_once
from ..storage.audit import append_event
from ..testing.comparator import compare
from ..testing.oracle import ReferenceOracle
from ..testing.shrink import proposals
from .coverage import coverage_and_obligations
from .reports import CaseEvidence, Counterexample, CoverageResult, TranslationReport

MISMATCHES = {"RETURN_MISMATCH", "TYPE_MISMATCH"}


class SemanticVerifier:
    def __init__(self, backend):
        self.backend = backend
        self.oracle = ReferenceOracle(backend)
        self.target_executions = 0
        self.counterexamples: dict[str, Counterexample] = {}

    def case(self, workspace, case):
        reference, cached = self.oracle.get(case)
        actual = None
        if reference.result.status == "OK":
            self.target_executions += 1
            actual = self.backend.execute(workspace, case).result
        comparison = compare(reference.result, actual)
        confirmed = comparison.code == "MATCH"
        if comparison.code in MISMATCHES:
            source_stable = self.oracle.replay(case, reference)
            self.target_executions += 1
            replay = self.backend.execute(workspace, case).result
            if not source_stable:
                reference = self.oracle.unresolved(case, "SOURCE_NONDETERMINISTIC")
                comparison = compare(reference.result, actual)
            elif actual != replay:
                comparison = compare(reference.result, None)
            else:
                confirmed = True
        return CaseEvidence(schema_version=1, input=case, reference=reference, actual=actual, comparison=comparison.code,
                            pointer=comparison.pointer, confirmed=confirmed, reference_cached=cached)

    def witness(self, candidate_id, evidence, *, original_case_id=None, history=()):
        if evidence.comparison not in MISMATCHES or not evidence.confirmed:
            raise ValueError("unconfirmed failures are not counterexamples")
        identity = digest(canonical_bytes([candidate_id, evidence.input.model_dump(mode="json")]))[7:31]
        item = Counterexample(schema_version=1, id="ce-" + identity, candidate_id=candidate_id,
                              source_digest=self.backend.loaded.source_digest, input=evidence.input,
                              expected=evidence.reference.result.outcome, actual=evidence.actual.outcome,
                              category=evidence.comparison, seed=self.backend.config.seed,
                              original_case_id=original_case_id or evidence.input.case_id, shrink_history=history)
        if item.id not in self.counterexamples:
            sha = write_once(self.backend.store.run, "counterexamples/" + item.id + ".json", canonical_bytes(item))
            append_event(self.backend.store.run, "COUNTEREXAMPLE_CONFIRMED", task_digest=self.backend.loaded.task_digest, evidence_digest=sha)
            self.counterexamples[item.id] = item
        return self.counterexamples[item.id]

    def shrink(self, workspace, candidate_id, original):
        emit("srcfa_stage", stage="SHRINK_COUNTEREXAMPLE")
        current, history = original, []
        before = self.oracle.executions + self.target_executions
        limit = self.backend.config.verifier.shrink_executions
        while self.oracle.executions + self.target_executions - before + 6 <= limit:
            improved = False
            for case in proposals(current.input):
                if self.oracle.executions + self.target_executions - before + 6 > limit:
                    break
                tested = self.case(workspace, case)
                if tested.confirmed and tested.comparison == original.comparison:
                    history.append(current.input)
                    current, improved = tested, True
                    break
            if not improved:
                break
        return self.witness(candidate_id, current, original_case_id=original.input.case_id, history=history)

    def evaluate(self, candidate, build, corpus, *, adaptive_complete=False, shrink=False):
        loaded, config = self.backend.loaded, self.backend.config
        cases, witnesses = [], []
        compiled = all(check.status == "PASS" for check in (build.syntax, build.interface, build.audit))
        planned = len(corpus.cases())
        emit("srcfa_suite", candidate=candidate.candidate_id, planned=planned, adaptive=adaptive_complete)
        if compiled:
            for index, case in enumerate(corpus.cases(), 1):
                emit("srcfa_case_start", index=index, planned=planned, case_id=case.case_id)
                evidence = self.case(build.workspace_id, case)
                cases.append(evidence)
                emit("srcfa_case_end", index=index, planned=planned, case_id=case.case_id,
                     comparison=evidence.comparison, confirmed=evidence.confirmed)
                if evidence.confirmed and evidence.comparison in MISMATCHES:
                    witnesses.append(self.witness(candidate.candidate_id, evidence))
            if shrink:
                for evidence in [c for c in cases if c.confirmed and c.comparison in MISMATCHES][:config.verifier.max_counterexamples_per_feedback]:
                    witnesses.append(self.shrink(build.workspace_id, candidate.candidate_id, evidence))
        matched = sum(c.comparison == "MATCH" and c.confirmed for c in cases)
        mismatched = sum(c.comparison in MISMATCHES and c.confirmed for c in cases)
        unresolved = len(cases) - matched - mismatched
        planned = len(corpus.cases())
        semantic = SemanticResult(status="NOT_RUN" if not compiled else "PASS" if matched == planned and planned else "FAIL",
                                  planned=planned, executed=len(cases), matched=matched, mismatched=mismatched, unresolved=unresolved)
        coverage, obligations = coverage_and_obligations(loaded, self.backend.analysis, cases)
        if not compiled:
            coverage = CoverageResult(status="NOT_RUN", source_branches_hit=0, source_branches_total=len(self.backend.analysis.branches),
                                      unhit=[b.id for b in self.backend.analysis.branches])
        gate = (compiled and semantic.status == "PASS" and coverage.status == "PASS"
                and all(not o.required or o.status == "SATISFIED_ON_TESTS" for o in obligations))
        infrastructure = (any(c.status == "INFRA_ERROR" for c in (build.syntax, build.interface, build.audit))
                          or any(c.comparison == "INFRA_ERROR" or c.reference.result.status == "INFRA_ERROR" for c in cases))
        status = ("INFRA_ERROR" if infrastructure else "ACCEPTED_EMPIRICAL" if gate and adaptive_complete else "DEV_PASS" if gate else
                  "INVALID" if build.syntax.status == "POLICY_REJECTED" else "REPAIR_REQUIRED")
        return TranslationReport(schema_version=1, task_id=loaded.task.id, candidate_id=candidate.candidate_id,
                  source_digest=loaded.source_digest, task_digest=loaded.task_digest, status=status, syntax=build.syntax,
                  interface=build.interface, audit=build.audit, semantic=semantic, cases=cases, coverage=coverage,
                  obligations=obligations, counterexamples=list({c.id: c for c in witnesses}.values()), corpus_digest=corpus.identity(), seed=config.seed,
                  adaptive_complete=adaptive_complete, assurance="EMPIRICAL" if status == "ACCEPTED_EMPIRICAL" else "NONE",
                  limitations=("Empirical scalar-function agreement is not proof of Python–Lean equivalence.",
                               "Only the declared closed expression policy and conservative Python AST subset are supported.",
                               "Coverage measures original Python statement arcs; Boolean short-circuit internals have separate input obligations.",
                               "Held-out evaluation, symbolic checking and proof checking are NOT_RUN."))

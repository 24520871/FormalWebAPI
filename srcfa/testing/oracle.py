"""Cache only replay-stable outcomes with complete source/runner context keys."""
from __future__ import annotations

from ..executors.protocol import ExecutionEvidence
from ..schemas import Digest, ExecutionResult, InputCase, Versioned
from ..serialization import canonical_bytes, digest, parse_json, safe_read
from ..storage.artifacts import write_once


class InvalidReference(Versioned):
    context_digest: Digest
    input: InputCase
    evidence: ExecutionEvidence


class ReferenceOracle:
    def __init__(self, backend):
        self.backend = backend
        loaded = backend.loaded
        self.context = {"schema_version": 1, "task": loaded.task_digest, "source": loaded.source_digest,
                        "fixture": loaded.fixture_digest, "codec": loaded.task.interface.codec,
                        "template": backend.template_digest, "runtime_lock": backend.lock,
                        "analysis": digest(canonical_bytes(backend.analysis))}
        self.cache: dict[str, ExecutionEvidence] = {}
        self.requests = self.executions = self.cache_hits = 0

    def invalid_path(self, case):
        identity = digest(canonical_bytes({"context": self.context, "args": [arg.model_dump(mode="json") for arg in case.args]}))[7:]
        return "oracle-invalid/" + identity + ".json"

    def invalid(self, case):
        name = self.invalid_path(case)
        if not (self.backend.store.run / name).exists():
            return None
        saved = InvalidReference.model_validate(parse_json(safe_read(self.backend.store.run, name)))
        if saved.context_digest != digest(canonical_bytes(self.context)) or saved.input.args != case.args or saved.evidence.result.status == "OK":
            raise RuntimeError("invalid-reference integrity failure")
        # A different case ID cannot hide an already unresolved argument tuple.
        result = ExecutionResult.model_validate({**saved.evidence.result.model_dump(mode="json"), "case_id": case.case_id})
        return ExecutionEvidence(schema_version=1, result=result, runtime_version=saved.evidence.runtime_version)

    def invalidate(self, case, evidence):
        if evidence.result.status == "OK":
            raise ValueError("successful outcomes are not invalid-reference receipts")
        existing = self.invalid(case)
        if existing:
            return existing
        saved = InvalidReference(schema_version=1, context_digest=digest(canonical_bytes(self.context)), input=case, evidence=evidence)
        write_once(self.backend.store.run, self.invalid_path(case), canonical_bytes(saved))
        return evidence

    def unresolved(self, case, diagnostic):
        evidence = ExecutionEvidence(schema_version=1, result=ExecutionResult(schema_version=1, case_id=case.case_id,
                                     status="UNSUPPORTED", diagnostic=diagnostic))
        return self.invalidate(case, evidence)

    def replay(self, case: InputCase, expected: ExecutionEvidence) -> bool:
        self.executions += 1
        actual = self.backend.reference(case)
        if actual == expected:
            return True
        if actual.result.status != "OK":
            self.invalidate(case, actual)
        else:
            self.unresolved(case, "SOURCE_NONDETERMINISTIC")
        return False

    def get(self, case: InputCase) -> tuple[ExecutionEvidence, bool]:
        self.requests += 1
        invalid = self.invalid(case)
        if invalid:
            return invalid, False
        key = digest(canonical_bytes({"context": self.context, "input": case.model_dump(mode="json")}))[7:]
        path = self.backend.store.run / f"oracle/{key}.json"
        if key not in self.cache and path.exists():
            saved = ExecutionEvidence.model_validate(parse_json(safe_read(self.backend.store.run, f"oracle/{key}.json")))
            if saved.result.status != "OK" or saved.result.case_id != case.case_id or not self.replay(case, saved):
                return self.unresolved(case, "SOURCE_CACHE_REPLAY_FAILED"), True
            self.cache[key] = saved
        if key in self.cache:
            evidence = self.cache[key]
            saved = safe_read(self.backend.store.run, f"oracle/{key}.json")
            if saved != canonical_bytes(evidence):
                raise RuntimeError("reference cache integrity failure")
            self.cache_hits += 1
            if self.cache_hits % 8 == 0 and not self.replay(case, evidence):
                return self.unresolved(case, "SOURCE_NONDETERMINISTIC"), True
            return evidence, True
        self.executions += 1
        first = self.backend.reference(case)
        if first.result.status != "OK":
            return self.invalidate(case, first), False
        if not self.replay(case, first):
            return self.unresolved(case, "SOURCE_NONDETERMINISTIC"), False
        write_once(self.backend.store.run, f"oracle/{key}.json", canonical_bytes(first))
        self.cache[key] = first
        return first, False

from __future__ import annotations

from typing import Literal, Protocol

from ..schemas import CheckResult, Digest, ExecutionResult, Identifier, InputCase, SequenceOf, Versioned


class BuildResult(Versioned):
    workspace_id: str | None
    implementation_digest: Digest
    syntax: CheckResult
    interface: CheckResult
    audit: CheckResult


class ExecutionEvidence(Versioned):
    result: ExecutionResult
    source_branches: SequenceOf[Identifier] = ()
    runtime_version: str | None = None


class SandboxBackend(Protocol):
    def build(self, body: str) -> BuildResult: ...
    def execute(self, workspace_id: str, case: InputCase) -> ExecutionEvidence: ...
    def reference(self, case: InputCase) -> ExecutionEvidence: ...
    def cleanup(self, workspace_id: str) -> None: ...
    def check_proof(self) -> CheckResult: ...

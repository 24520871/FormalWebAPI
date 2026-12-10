"""Real reference/candidate execution on separate owned, offline sbx instances."""
from __future__ import annotations

import base64
from pathlib import Path
import re
import subprocess
import time
import uuid

from pydantic import ValidationError

from harness.sandbox_executor import SandboxTransport
from harness.sandbox_lifecycle import DisposableSandboxes, SandboxLimits, runtime_lock
from harness.progress import emit

from ..analyzer.python_ast import SourceAnalysis
from ..budget import Budget, BudgetExhausted
from ..config import Config, ROOT
from ..schemas import CheckResult, ExecutionResult, InputCase
from ..serialization import canonical_bytes, digest, parse_json, safe_read
from ..storage.artifacts import ArtifactStore, write_once
from ..storage.audit import append_event
from ..tasks import LoadedTask
from ..verifier.policy import PolicyRejected
from .protocol import BuildResult, ExecutionEvidence
from .templates import lean_files

AUDITOR = "benchmarks/vampi/verification/evaluators/CandidateAudit.lean"
TRUSTED_FILES = ("srcfa/executors/python_worker.py", "srcfa/executors/lean_driver.py",
                 "srcfa/executors/templates.py", "srcfa/verifier/policy.py", AUDITOR,
                 "harness/sandbox_worker.py", "lean-toolchain", "lakefile.lean", "lake-manifest.json")


def template_identity() -> str:
    return digest(canonical_bytes({name: digest(safe_read(ROOT, name)) for name in TRUSTED_FILES}))


def classify(result: dict) -> str:
    if result.get("exit_code") == 124:
        return "TIMEOUT"
    if type(result.get("exit_code")) is not int:
        return "INFRA_ERROR"
    if result.get("stdout_truncated") or result.get("stderr_truncated"):
        return "PROTOCOL_ERROR"
    if result["exit_code"] in (-9, 137, 153):
        return "RESOURCE_LIMIT"
    if result["exit_code"] != 0:
        return "CRASH"
    if result.get("ok") is not True:
        return "INFRA_ERROR"
    return "OK"


def parse_execution(raw: dict, case: InputCase, output_type: str, limit: int, *, reference: bool) -> ExecutionEvidence:
    status = classify(raw)
    def failure(code):
        return ExecutionEvidence(schema_version=1, result=ExecutionResult(schema_version=1, case_id=case.case_id, status=code))
    if status != "OK":
        return failure(status)
    stdout = raw.get("stdout", "")
    # JSONL frames are separated by LF, not by Unicode characters such as
    # U+0085/U+2028/U+2029 that are legal inside a JSON string.
    if (raw.get("stderr") or not isinstance(stdout, str) or len(stdout.encode("utf-8")) > limit
            or not stdout.endswith("\n") or stdout.count("\n") != 1):
        return failure("PROTOCOL_ERROR")
    try:
        parsed = parse_json(stdout, limit=limit)
        evidence = (ExecutionEvidence.model_validate(parsed) if reference else
                    ExecutionEvidence(schema_version=1, result=ExecutionResult.model_validate(parsed)))
        if evidence.result.case_id != case.case_id:
            return failure("PROTOCOL_ERROR")
        if evidence.result.outcome and evidence.result.outcome.value.type != output_type:
            return failure("PROTOCOL_ERROR")
        return evidence
    except (ValueError, TypeError, RecursionError, ValidationError):
        return failure("PROTOCOL_ERROR")


class RealSandboxBackend:
    def __init__(self, store: ArtifactStore, loaded: LoadedTask, analysis: SourceAnalysis,
                 config: Config, *, budget: Budget | None = None):
        self.store, self.loaded, self.analysis, self.config, self.budget = store, loaded, analysis, config, budget
        self.lock = runtime_lock(config.repository_path(config.runtime_lock))
        self.limits = SandboxLimits()
        self.lifecycle = DisposableSandboxes(store.run, lock=self.lock, limits=self.limits)
        self.workspaces: dict[str, str] = {}
        self.reference_workspace = None
        self.serial = max((int(p.stem.split("-")[-1]) for p in (store.run / "evidence").glob("worker-*.json")), default=0)
        self.template_digest = template_identity()

    def timeout(self, requested: float) -> float:
        if self.budget:
            remaining = self.budget.snapshot()["remaining_wall_s"]
            if remaining <= 0:
                raise BudgetExhausted("worker wall budget exhausted")
            return min(requested, remaining)
        return requested

    def __enter__(self):
        if self.analysis.unsupported_features:
            raise ValueError("unsupported source must not be executed")
        self.store.verify_task(self.loaded)
        self.lifecycle.__enter__()
        try:
            self.reference_transport = SandboxTransport(self.lifecycle.names["agent"], lock=self.lock, limits=self.limits)
            self.candidate_transport = SandboxTransport(self.lifecycle.names["eval"], lock=self.lock, limits=self.limits)
            self.reference_workspace = self.new_workspace(self.reference_transport, {
                "Task.json": canonical_bytes(self.loaded.task), "Analysis.json": canonical_bytes(self.analysis),
                "Reference.py": safe_read(ROOT, "srcfa/executors/python_worker.py"),
                **{"source/" + name: data for name, data in self.loaded.source},
            })
            return self
        except BaseException:
            self.lifecycle.close()
            raise

    def __exit__(self, exc_type, exc, tb):
        return self.lifecycle.__exit__(exc_type, exc, tb)

    def record(self, stage: str, result: dict, *, elapsed_s: float, argv=None) -> None:
        self.serial += 1
        payload = {"schema_version": 1, "stage": stage, "result": result, "elapsed_s": elapsed_s,
                   "argv": argv, "classification": classify(result) if stage == "command" else None}
        evidence = write_once(self.store.run, f"evidence/worker-{self.serial:06d}.json", canonical_bytes(payload))
        append_event(self.store.run, "WORKER_RESULT", task_digest=self.loaded.task_digest, evidence_digest=evidence)

    def rpc(self, transport, remote, action, args, timeout):
        argv = args.get("argv") or []
        worker = "Python" if transport is self.reference_transport else "Lean"
        operation = argv[3] if len(argv) > 3 and argv[2] == "Driver.py" else action
        emit("srcfa_worker", worker=worker, operation=operation, status="running")
        started = time.monotonic()
        try:
            result = transport.call(remote, action, args, timeout=self.timeout(timeout))
        except BudgetExhausted:
            raise
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            result = {"ok": False, "error": type(error).__name__}
        self.record(action, result, elapsed_s=round(time.monotonic() - started, 6), argv=args.get("argv"))
        status = classify(result) if action == "command" else "OK" if result.get("ok") else "INFRA_ERROR"
        emit("srcfa_worker", worker=worker, operation=operation, status=status,
             elapsed_s=round(time.monotonic() - started, 2))
        return result

    def new_workspace(self, transport, files):
        remote = "/var/lib/formalwebapi-runs/srcfa-" + uuid.uuid4().hex
        result = self.rpc(transport, remote, "init", {"files": {name: base64.b64encode(data).decode("ascii") for name, data in files.items()}}, 30)
        if result.get("ok") is not True:
            raise RuntimeError("isolated worker initialization failed; see evidence")
        return remote

    def build(self, body: str) -> BuildResult:
        self.store.verify_task(self.loaded)
        if template_identity() != self.template_digest:
            raise RuntimeError("trusted execution templates changed during run")
        skipped = CheckResult(status="NOT_RUN")
        identity = digest(body.encode("utf-8"))
        try:
            files = lean_files(body, self.loaded.task.interface)
        except (PolicyRejected, RecursionError):
            return BuildResult(schema_version=1, workspace_id=None, implementation_digest=identity,
                               syntax=CheckResult(status="POLICY_REJECTED", diagnostics=("expression outside the supported policy",)),
                               interface=skipped, audit=skipped)
        files.update({"Driver.py": safe_read(ROOT, "srcfa/executors/lean_driver.py"),
                      "_trusted/CandidateAudit.lean": safe_read(ROOT, AUDITOR)})
        remote = self.new_workspace(self.candidate_transport, files)
        self.workspaces[remote] = identity
        nonce = uuid.uuid4().hex
        checks = {}
        try:
            for stage in ("implementation", "audit", "runner"):
                emit("srcfa_stage", stage={"implementation": "COMPILE", "audit": "DEPENDENCY_AUDIT", "runner": "INTERFACE_CHECK"}[stage])
                append_event(self.store.run, "COMPILE" if stage == "implementation" else "DEPENDENCY_AUDIT" if stage == "audit" else "INTERFACE_CHECK",
                             task_digest=self.loaded.task_digest)
                result = self.rpc(self.candidate_transport, remote, "command", {"argv": ["python3", "-I", "Driver.py", stage,
                                  self.loaded.task.interface.lean_name, nonce]}, self.config.verifier.build_timeout_s)
                classification = classify(result)
                passed = classification == "OK"
                if stage == "audit" and passed:
                    prefix = f"PROOF_CHECK_RESULT {nonce} "
                    lines = result.get("stdout", "").splitlines()
                    receipts = [parse_json(line[len(prefix):]) for line in lines if line.startswith(prefix)]
                    target = "SRCFA.Generated." + self.loaded.task.interface.lean_name
                    passed = (len(receipts) == 1 and receipts[0].get("result") == "PASS"
                              and target in receipts[0].get("declaration_names", [])
                              and all(name == target or name.startswith(target + ".") for name in receipts[0].get("declaration_names", []))
                              and isinstance(receipts[0].get("unsafe_declarations"), list)
                              and all(re.fullmatch(re.escape(target) + r"(?:\._closed_[0-9]+)*\._cstage[0-9]+", name)
                                      for name in receipts[0]["unsafe_declarations"]))
                # No warning is approved in the generated implementation/interface.
                if stage != "audit" and (result.get("stdout") or result.get("stderr")):
                    passed = False
                status = ("PASS" if passed else "TIMEOUT" if classification == "TIMEOUT" else
                          "INFRA_ERROR" if classification == "INFRA_ERROR" else "FAIL")
                diagnostic = (result.get("stdout", "") + result.get("stderr", ""))[-8192:]
                checks[stage] = CheckResult(status=status, diagnostics=(diagnostic,) if diagnostic else ())
                if not passed:
                    self.cleanup(remote)
                    return BuildResult(schema_version=1, workspace_id=None, implementation_digest=identity,
                                       syntax=checks.get("implementation", skipped), interface=checks.get("runner", skipped),
                                       audit=checks.get("audit", skipped))
            return BuildResult(schema_version=1, workspace_id=remote, implementation_digest=identity,
                               syntax=checks["implementation"], interface=checks["runner"], audit=checks["audit"])
        except BaseException:
            if remote in self.workspaces:
                self.cleanup(remote)
            raise

    def input(self, transport, remote, case):
        if tuple(v.type for v in case.args) != self.loaded.task.interface.input_types:
            return "DOMAIN_REJECTED"
        data = canonical_bytes(case)
        if len(data) > self.loaded.task.validation.max_input_bytes:
            return "DOMAIN_REJECTED"
        result = self.rpc(transport, remote, "put", {"files": {"Input.json": base64.b64encode(data).decode("ascii")}}, 10)
        return None if result.get("ok") is True else "INFRA_ERROR"

    def reference(self, case: InputCase) -> ExecutionEvidence:
        remote = self.reference_workspace
        return self._execute(self.reference_transport, remote, case, reference=True)

    def execute(self, workspace_id: str, case: InputCase) -> ExecutionEvidence:
        if workspace_id not in self.workspaces:
            raise ValueError("unknown or cleaned candidate workspace")
        return self._execute(self.candidate_transport, workspace_id, case, reference=False)

    def _execute(self, transport, remote, case, *, reference):
        rejected = self.input(transport, remote, case)
        if rejected:
            return ExecutionEvidence(schema_version=1, result=ExecutionResult(schema_version=1, case_id=case.case_id, status=rejected))
        argv = (["python3", "-I", "Reference.py"] if reference else
                ["python3", "-I", "Driver.py", "execute", self.loaded.task.interface.lean_name, "0" * 32])
        result = self.rpc(transport, remote, "command", {"argv": argv}, self.config.verifier.case_timeout_s)
        # Envelope metadata has its own fixed allowance; returned value remains bounded.
        limit = self.loaded.task.validation.max_output_bytes + (8192 if reference else 0)
        evidence = parse_execution(result, case, self.loaded.task.interface.output_type, limit, reference=reference)
        if evidence.result.outcome and len(canonical_bytes(evidence.result)) > self.loaded.task.validation.max_output_bytes:
            return ExecutionEvidence(schema_version=1, result=ExecutionResult(schema_version=1, case_id=case.case_id, status="PROTOCOL_ERROR"))
        return evidence

    def cleanup(self, workspace_id: str) -> None:
        if workspace_id not in self.workspaces:
            raise ValueError("refusing to clean an unowned workspace")
        del self.workspaces[workspace_id]
        result = self.rpc(self.candidate_transport, workspace_id, "cleanup", {}, 15)
        if result.get("ok") is not True:
            raise RuntimeError("workspace cleanup failed; disposable sandbox cleanup still required")

    def check_proof(self) -> CheckResult:
        return CheckResult(status="UNSUPPORTED", diagnostics=("M5 proof checking is not part of the translation verifier",))

"""Opt-in actual sbx/Lean execution. No fake compiler or sandbox backend."""
import os
from pathlib import Path
import unittest

from srcfa.analyzer.python_ast import analyze
from srcfa.config import ROOT, Config
from srcfa.executors.sandbox_backend import RealSandboxBackend, parse_execution
from srcfa.schemas import ImplementationProposal
from srcfa.storage.artifacts import ArtifactStore
from srcfa.storage.run import identities
from srcfa.tasks import load_task
from srcfa.verifier.semantic import SemanticVerifier


@unittest.skipUnless(os.environ.get("RUN_SRCFA_INTEGRATION") == "1", "opt-in real SRCFA worker tests")
class ExecutionIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loaded = load_task(ROOT / "benchmarks/pure/access/task.yaml")
        cls.store = ArtifactStore.create(ROOT / "results/raw_outputs/srcfa")
        cls.store.snapshot_task(cls.loaded)
        cls.backend = RealSandboxBackend(cls.store, cls.loaded, analyze(cls.loaded), Config(schema_version=1))
        cls.backend.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.backend.__exit__(None, None, None)

    def test_01_correct_and_wrong_candidates_use_actual_runtimes(self):
        wrong = self.backend.build("arg2 && (arg0 == arg1)")
        self.assertEqual(wrong.syntax.status, "PASS", wrong)
        self.assertEqual(wrong.interface.status, "PASS", wrong)
        self.assertEqual(wrong.audit.status, "PASS", wrong)
        matched = 0
        for case in self.loaded.fixtures:
            reference = self.backend.reference(case)
            actual = self.backend.execute(wrong.workspace_id, case)
            self.assertEqual(reference.result.status, "OK", reference)
            self.assertEqual(actual.result.status, "OK", actual)
            matched += reference.result.outcome == actual.result.outcome
        self.assertEqual(matched, 2)
        self.backend.cleanup(wrong.workspace_id)
        correct = self.backend.build("arg2 || (arg0 == arg1)")
        self.assertEqual(correct.interface.status, "PASS", correct)
        for case in self.loaded.fixtures:
            self.assertEqual(self.backend.reference(case).result.outcome, self.backend.execute(correct.workspace_id, case).result.outcome)
        self.backend.cleanup(correct.workspace_id)

    def test_02_wrong_type_compile_error_and_forbidden_policy(self):
        for body in ("0", "arg2 + true"):
            result = self.backend.build(body)
            self.assertEqual(result.syntax.status, "FAIL", result)
            self.assertTrue(result.syntax.diagnostics)
            self.assertIsNone(result.workspace_id)
        for body in ("sorry", "by native_decide", "import Lean", "IO.println true", "Nat.ofInt arg0", "true\naxiom forged : False"):
            result = self.backend.build(body)
            self.assertEqual(result.syntax.status, "POLICY_REJECTED")

    def test_03_actual_isolation_timeout_and_forged_stdout(self):
        candidate = self.backend.build("true")
        remote = candidate.workspace_id
        self.assertIsNotNone(remote)
        script = ('import os,pathlib,socket; '
                  'assert not pathlib.Path("source/source.py").exists(); '
                  'assert not pathlib.Path("/var/lib/formalwebapi-runs").exists(); '
                  'assert "OPENROUTER_API_KEY" not in os.environ; '
                  'assert [name for _, name in socket.if_nameindex()] == ["lo"]; '
                  '\ntry: pathlib.Path("/etc/srcfa-escape").write_text("escape")\n'
                  'except OSError: pass\nelse: raise AssertionError("write escape")\n'
                  'try: socket.create_connection(("192.0.2.1", 443), timeout=0.2)\n'
                  'except OSError: pass\nelse: raise AssertionError("network escape")\n')
        raw = self.backend.rpc(self.backend.candidate_transport, remote, "command", {"argv": ["python3", "-I", "-c", script]}, 5)
        self.assertEqual(raw.get("exit_code"), 0, raw)
        raw = self.backend.rpc(self.backend.candidate_transport, remote, "command", {"argv": ["python3", "-I", "-c", "while True: pass"]}, 0.2)
        self.assertEqual(raw["exit_code"], 124, raw)
        raw = self.backend.rpc(self.backend.candidate_transport, remote, "command", {"argv": ["python3", "-I", "-c", 'print("forged"); print("{}")']}, 5)
        result = parse_execution(raw, self.loaded.fixtures[0], "Bool", 16384, reference=False)
        self.assertEqual(result.result.status, "PROTOCOL_ERROR")
        self.backend.cleanup(remote)

    def test_04_shrinking_replays_both_real_runtimes_within_its_execution_budget(self):
        body = "arg2 && (arg0 == arg1)"
        candidate = self.store.add_candidate(ImplementationProposal(schema_version=1, kind="implementation", base_candidate_id=None, lean_body=body),
                    loaded=self.loaded, toolchain_digest=identities(self.loaded, self.backend.config, None)["toolchain_digest"],
                    template_digest=self.backend.template_digest, model_revision="explicit-integration-fixture",
                    prompt_version="integration.v1", iteration=0)
        build = self.backend.build(body)
        self.assertIsNotNone(build.workspace_id, build)
        try:
            verifier = SemanticVerifier(self.backend)
            original = verifier.case(build.workspace_id, self.loaded.fixtures[1])
            self.assertTrue(original.confirmed)
            verifier.witness(candidate.candidate_id, original)
            before = verifier.oracle.executions + verifier.target_executions
            shrunk = verifier.shrink(build.workspace_id, candidate.candidate_id, original)
            used = verifier.oracle.executions + verifier.target_executions - before
            self.assertLessEqual(used, self.backend.config.verifier.shrink_executions)
            self.assertTrue(shrunk.shrink_history)
            magnitude = lambda case: sum(abs(int(value.value)) for value in case.args if value.type == "Int")
            self.assertLess(magnitude(shrunk.input), magnitude(original.input))
            self.assertEqual(shrunk.original_case_id, original.input.case_id)
            replay = verifier.case(build.workspace_id, shrunk.input)
            self.assertTrue(replay.confirmed)
            self.assertEqual(replay.comparison, original.comparison)
        finally:
            self.backend.cleanup(build.workspace_id)

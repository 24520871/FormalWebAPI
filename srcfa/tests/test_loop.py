"""UNIT ONLY: fake LLM + fake execution backend, never research evidence."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from srcfa.agents.provider import ProviderError
from srcfa.config import Config, LoopConfig, ROOT, VerifierConfig
from srcfa.executors.protocol import BuildResult
from srcfa.executors.sandbox_backend import template_identity
from srcfa.orchestrator import run_translation
from srcfa.schemas import CheckResult
from srcfa.serialization import digest, parse_json, safe_read
from srcfa.tasks import load_task
from srcfa.tests.test_loop_integration import FakeLLMForE2E
from srcfa.tests.test_semantic import UnitFakeBackend


class UnitFakeLoopBackend(UnitFakeBackend):
    def __init__(self, store, loaded, analysis, config, *, budget=None):
        self.store, self.loaded, self.analysis, self.config = store, loaded, analysis, config
        self.template_digest = template_identity()
        self.lock = {"unit-fake": True}
        self.unresolved = self.flaky = False
        self.calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def build(self, body):
        passed = CheckResult(status="PASS")
        return BuildResult(schema_version=1, workspace_id=body, implementation_digest=digest(body.encode()),
                           syntax=passed, interface=passed, audit=passed)

    def execute(self, workspace_id, case):
        mapping = {"arg2 && (arg0 == arg1)": "AND", "false": "FALSE", "arg2 || (arg0 == arg1)": "OR"}
        return super().execute(mapping[workspace_id], case)


class LoopUnitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.loaded = load_task(ROOT / "benchmarks/pure/access/task.yaml")

    def config(self, **loop):
        return Config(schema_version=1, output_dir=self.temp.name, loop=LoopConfig(**loop),
                      verifier=VerifierConfig(fixed_dev_cases=16, adaptive_case_budget=4, shrink_executions=0))

    def run_fake(self, bodies, **loop):
        llm = FakeLLMForE2E(bodies)
        with patch("srcfa.orchestrator.RealSandboxBackend", UnitFakeLoopBackend):
            result = run_translation(self.loaded, self.config(**loop), provider=llm)
        return result, llm

    def test_malformed_initial_response_consumes_call_then_can_be_repaired(self):
        result, llm = self.run_fake(["MALFORMED", "arg2 || (arg0 == arg1)"])
        self.assertEqual(result["status"], "ACCEPTED_EMPIRICAL", result)
        self.assertEqual(result["budget"]["model_calls"], 2)
        self.assertIsNone(llm.requests[1]["base_candidate_id"])
        self.assertIn("INVALID_OR_DUPLICATE_PROPOSAL", llm.requests[1]["recent_feedback"][0])

    def test_duplicate_candidates_stop_and_their_calls_are_not_refunded(self):
        result, _ = self.run_fake(["arg2 && (arg0 == arg1)"] * 3)
        self.assertEqual(result["status"], "NO_PROGRESS")
        self.assertEqual(result["budget"]["model_calls"], 3)
        self.assertEqual(result["assurance"], "NONE")
        run = Path(result["directory"])
        self.assertEqual(len(list((run / "candidates").iterdir())), 1)
        self.assertFalse((run / "final/Implementation.lean").exists())

    def test_zero_repairs_and_call_cap_preserve_unaccepted_best_candidate(self):
        result, llm = self.run_fake(["arg2 && (arg0 == arg1)"], max_repair_rounds=0, max_model_calls=1)
        self.assertEqual(result["status"], "BUDGET_EXHAUSTED")
        self.assertIsNotNone(result["best_candidate_id"])
        self.assertEqual(len(llm.requests), 1)
        self.assertEqual(result["budget"]["repair_rounds"], 0)
        self.assertEqual(result["formal"], "NOT_RUN")

    def test_budget_reserves_initial_call_before_provider_and_cannot_fake_usage(self):
        class UnitFailingProvider:
            def __init__(self):
                self.calls = 0
            def complete(self, *args, **kwargs):
                self.calls += 1
                raise ProviderError("HTTP_ERROR", http_status=429)
        llm = UnitFailingProvider()
        with patch("srcfa.orchestrator.RealSandboxBackend", UnitFakeLoopBackend):
            result = run_translation(self.loaded, self.config(), provider=llm)
        self.assertEqual(result["status"], "INFRA_ERROR")
        self.assertEqual(result["reason"], "PROVIDER_HTTP_ERROR")
        self.assertEqual(result["provider_error"]["http_status"], 429)
        self.assertEqual(llm.calls, 1)
        self.assertEqual(result["budget"]["model_calls"], 1)
        self.assertIsNone(parse_json(safe_read(Path(result["directory"]), "final/metrics.json"))["input_tokens"])

    def test_context_or_output_reservation_failure_makes_no_provider_call(self):
        result, llm = self.run_fake([], max_total_output_tokens=1)
        self.assertEqual(result["status"], "BUDGET_EXHAUSTED")
        self.assertEqual(result["budget"]["model_calls"], 0)
        self.assertFalse(llm.requests)

    def test_regression_challenger_is_not_used_as_next_repair_base(self):
        result, llm = self.run_fake(["arg2 && (arg0 == arg1)", "false", "arg2 || (arg0 == arg1)"])
        self.assertEqual(result["status"], "ACCEPTED_EMPIRICAL")
        self.assertEqual(llm.requests[1]["base_candidate_id"], llm.requests[2]["base_candidate_id"])
        self.assertIn("REGRESSION_REJECTED", llm.requests[2]["recent_feedback"])

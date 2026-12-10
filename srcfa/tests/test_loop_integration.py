"""E2E tests use an explicitly fake LLM and actual isolated Python/Lean workers."""
import json
import os
from pathlib import Path
import unittest

from srcfa.agents.provider import Completion, TokenUsage
from srcfa.config import Config, ROOT, VerifierConfig
from srcfa.orchestrator import run_translation
from srcfa.replay import replay_counterexample
from srcfa.serialization import parse_json, safe_read
from srcfa.tasks import load_task


class FakeLLMForE2E:
    """Scripted model used ONLY by tests; all compiler/oracle evidence is real."""
    def __init__(self, bodies):
        self.bodies = iter(bodies)
        self.requests = []

    def complete(self, messages, *, max_output_tokens, timeout_s):
        request = json.loads(messages[-1].content)
        self.requests.append(request)
        body = next(self.bodies)
        if body == "INTERRUPT":
            raise KeyboardInterrupt
        content = body if body == "MALFORMED" else json.dumps({"schema_version": 1, "kind": "implementation",
                   "base_candidate_id": request["base_candidate_id"], "lean_body": body})
        return Completion(schema_version=1, request_id="fake-llm-e2e", requested_model="explicit-unit-fake", reported_model="explicit-unit-fake",
                          provider="unit-test-only", content=content, finish_reason="stop", usage=TokenUsage(input_tokens=30, output_tokens=60))


@unittest.skipUnless(os.environ.get("RUN_SRCFA_INTEGRATION") == "1", "opt-in fake LLM plus real worker E2E")
class LoopIntegrationTests(unittest.TestCase):
    def config(self):
        return Config(schema_version=1, verifier=VerifierConfig(fixed_dev_cases=16, adaptive_case_budget=4, shrink_executions=0))

    def test_repair_regression_rejection_freeze_and_counterexample_replay(self):
        llm = FakeLLMForE2E(["arg2 && (arg0 == arg1)", "false", "arg2 || (arg0 == arg1)"])
        result = run_translation(load_task(ROOT / "benchmarks/pure/access/task.yaml"), self.config(), provider=llm)
        self.assertEqual(result["status"], "ACCEPTED_EMPIRICAL", result)
        self.assertEqual(result["budget"]["model_calls"], 3)
        self.assertEqual(result["formal"], "NOT_RUN")
        self.assertTrue(llm.requests[1]["verification"]["counterexamples"])
        self.assertIn("REGRESSION_REJECTED", llm.requests[2]["recent_feedback"])
        self.assertEqual(llm.requests[1]["base_candidate_id"], llm.requests[2]["base_candidate_id"])
        run = Path(result["directory"])
        self.assertIn(b"arg2 ||", safe_read(run, "final/Implementation.lean"))
        self.assertEqual(parse_json(safe_read(run, "sandbox-lifecycle.json"))["cleanup_complete"], True)
        metrics = parse_json(safe_read(run, "final/metrics.json"))
        self.assertEqual(metrics["final_fixed"]["matched"], metrics["final_fixed"]["planned"])
        first = parse_json(safe_read(run, "final/counterexamples.jsonl").splitlines()[0])
        replay = replay_counterexample(run, first["id"])
        self.assertEqual(replay["status"], "CONFIRMED", replay)

    def test_interrupt_charges_call_then_resume_revalidates_and_rejects_config_drift(self):
        loaded, config = load_task(ROOT / "benchmarks/pure/access/task.yaml"), self.config()
        interrupted = run_translation(loaded, config, provider=FakeLLMForE2E(["INTERRUPT"]))
        self.assertEqual(interrupted["status"], "INTERRUPTED")
        run = Path(interrupted["directory"])
        with self.assertRaises(ValueError):
            run_translation(loaded, Config.model_validate({**config.model_dump(mode="json"), "seed": 999}),
                            provider=FakeLLMForE2E([]), resume=run)
        resumed = run_translation(loaded, config, provider=FakeLLMForE2E(["arg2 || (arg0 == arg1)"]), resume=run)
        self.assertEqual(resumed["status"], "ACCEPTED_EMPIRICAL", resumed)
        self.assertEqual(resumed["budget"]["model_calls"], 2)
        self.assertEqual(resumed["budget"]["repair_rounds"], 1)
        self.assertIsNone(parse_json(safe_read(run, "final/metrics.json"))["input_tokens"])

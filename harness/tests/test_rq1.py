"""RQ1 score definitions and task-contract checks against the real Lean frontend."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from harness.interfaces import Endpoint, Settings
from harness.runner import prepare, write_json
from harness.rq1 import AUDITOR, TASK, run_worker, score
from harness.skills import NoSkills
from harness.tasks import ROOT


class ScoreTests(unittest.TestCase):
    def row(self, condition, solved, repairs=None):
        return {"skill_mode": condition, "solved": solved, "repair_rounds": repairs}

    def test_single_attempt_delta_and_successful_repairs(self):
        report = score([self.row("none", False), self.row("static", True, 2)], 1)
        self.assertEqual(report[0]["pass_at_k"], 0)
        self.assertEqual(report[1]["pass_at_k"], 1)
        self.assertEqual(report[1]["delta_percentage_points"], 100)
        self.assertEqual(report[1]["mean_repairs_solved"], 2)
        self.assertIsNone(report[0]["mean_repairs_solved"])
        self.assertIsNone(report[2]["pass_at_k"])

    def test_pass_at_k_groups_attempts_as_one_task(self):
        rows = [self.row("none", True, 0), self.row("none", False),
                self.row("static", True, 1), self.row("static", True, 2)]
        report = score(rows, 2)
        self.assertEqual(report[0]["pass_at_k"], 1)
        self.assertEqual(report[1]["delta_percentage_points"], 0)
        self.assertEqual(report[1]["mean_repairs_solved"], 1.5)

    def test_infrastructure_and_incomplete_runs_are_not_zero_scores(self):
        report = score([self.row("none", None), self.row("static", False)], 1)
        self.assertIsNone(report[0]["pass_at_k"])
        self.assertIsNone(report[1]["delta_percentage_points"])
        self.assertEqual(report[0]["infrastructure_failures"], 1)
        self.assertIsNone(score([self.row("none", False)], 2)[0]["pass_at_k"])


class RepairLoopTests(unittest.TestCase):
    def check_loop(self, max_repairs, accepted, expected_turns):
        with tempfile.TemporaryDirectory() as directory:
            prepared = prepare(TASK, Settings(Endpoint("test", "http://localhost:8000/v1"),
                                             output_dir=directory), NoSkills())
            prepared.manifest["rq1"] = {"max_repairs": max_repairs}
            write_json(prepared.directory / "manifest.json", prepared.manifest)
            runtime = MagicMock()
            session = runtime.start_session.return_value
            session.run.return_value = SimpleNamespace(
                final_response="```lean\ntheorem fixture : True := True.intro\n```",
                finish_reason="completed", events=[])
            sdk = MagicMock()
            sdk.return_value.__enter__.return_value = runtime
            def evaluate(*args):
                return {"round": args[2], "solved": accepted and args[2] == 1,
                        "compiled": True, "infrastructure_error": False, "feedback": "test diagnostic"}
            with patch.dict(os.environ, {"WEBAPI_MODEL_API_KEY": "fixture-key"}), \
                 patch.dict("sys.modules", {"deepseek_harness": SimpleNamespace(DeepSeekHarness=sdk)}), \
                 patch("harness.rq1.evaluate", side_effect=evaluate):
                self.assertEqual(run_worker(prepared.directory), 0)
            self.assertEqual(session.run.call_count, expected_turns)
            runtime.start_session.assert_called_once_with(prepared.session_id)
            if expected_turns > 1:
                self.assertIn("test diagnostic", session.run.call_args_list[1].args[0])
            result = json.loads((prepared.directory / "worker-result.json").read_text())
            self.assertEqual(result["repair_rounds"], expected_turns - 1)

    def test_no_repairs_means_one_submission(self):
        self.check_loop(0, False, 1)

    def test_repairs_stop_at_cap(self):
        self.check_loop(1, False, 2)

    def test_repairs_stop_after_acceptance(self):
        self.check_loop(3, True, 2)


@unittest.skipUnless(shutil.which("lean"), "Lean is required for task-contract integration checks")
class ContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="rq1-contract-")
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        # Synthetic test data only; no benchmark theorem or reference proof.
        (self.directory / "Fixed.lean").write_text(
            "def Fixed.handler (n : Nat) : Nat := n\n"
            "def Fixed.property (f : Nat → Nat) : Prop := ∀ n, f n = n\n")
        env = dict(os.environ, ELAN_TOOLCHAIN=(ROOT / "lean-toolchain").read_text().strip())
        result = subprocess.run(["lean", "-o", "Fixed.olean", "Fixed.lean"],
                                cwd=self.directory, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def check(self, declaration, accepted):
        candidate = self.directory / "Candidate.lean"
        candidate.write_text("import Fixed\n" + declaration)
        env = dict(os.environ, LEAN_PATH=str(self.directory),
                   ELAN_TOOLCHAIN=(ROOT / "lean-toolchain").read_text().strip())
        result = subprocess.run(["lean", "--run", str(AUDITOR), "--", str(candidate), "test-nonce",
                                 "Pilot.result", "--contract", "Pilot.result", "Fixed.property", "Fixed.handler"],
                                cwd=self.directory, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode == 0, accepted, result.stdout + result.stderr)
        if accepted:
            receipt = next(line for line in result.stdout.splitlines() if line.startswith("PROOF_CHECK_RESULT"))
            self.assertEqual(json.loads(receipt.split(" ", 2)[2])["contracts_checked"], ["Pilot.result"])
        else:
            self.assertIn("does not match", result.stderr)

    def test_exact_contract_accepted(self):
        self.check("theorem Pilot.result : Fixed.property Fixed.handler := by intro n; rfl\n", True)

    def test_definitionally_equal_expansion_accepted(self):
        self.check("theorem Pilot.result : ∀ n, Fixed.handler n = n := by intro n; rfl\n", True)

    def test_same_name_with_true_statement_rejected(self):
        self.check("theorem Pilot.result : True := True.intro\n", False)

    def test_extra_false_assumption_rejected(self):
        self.check("theorem Pilot.result (h : False) : Fixed.property Fixed.handler := h.elim\n", False)


if __name__ == "__main__":
    unittest.main()

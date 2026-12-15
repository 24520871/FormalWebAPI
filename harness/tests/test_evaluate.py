"""Task-specific evaluation smoke tests using temporary, trusted fixtures only.

No model calls. Reference fragments below validate the evaluator itself; the
evaluator never imports or exports reference proofs into an agent workspace.
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from harness.evaluate import evaluate_run, review_run
from harness.interfaces import Endpoint, Settings
from harness.runner import prepare
from harness.skills import NoSkills
from harness.tasks import ROOT

BENCH = ROOT / "benchmarks/vampi"
TASKS = BENCH / "benchmark_tasks"


@unittest.skipUnless(shutil.which("lake"), "Lean 4.15/Lake required")
class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="vampi-evaluator-")
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(Endpoint("test", "http://localhost:8000/v1"),
                                 output_dir=self.temp.name)

    def run_for(self, prefix):
        path = next(TASKS.glob(f"T{prefix}_*/*_001.json"))
        return prepare(path, self.settings, NoSkills())

    def test_t1_python_trace_contract_and_wrong_model(self):
        run = self.run_for(1)
        self.assertEqual({p.name for p in run.workspace.rglob("*.lean")}, {"lakefile.lean"})
        self.assertFalse(any("ground_truth" in p for p in run.manifest["input_sha256"]))
        (run.workspace / "Candidate.lean").write_text(
            'def handle (_ : String) : String := "{\\"status\\":500,\\"body\\":null,\\"users\\":[]}"\n')
        failed = evaluate_run(run.directory)
        self.assertEqual(failed["status"], "rejected")
        self.assertEqual(failed["checks"][-1]["name"], "python_behavior_traces")
        self.assertFalse(failed["checks"][-1]["ok"])
        self.assertIn("oracle_sha256", failed)

    def test_t1_driver_replays_independent_json_fixture(self):
        run = self.run_for(1)
        (run.workspace / "Candidate.lean").write_text(
            'def handle (_ : String) : String := "{\\"status\\":204,\\"users\\":[]}"\n')
        fixture = Path(self.temp.name) / "fixture.json"
        fixture.write_text(json.dumps({"cases": [
            {"case": "smoke", "input": {"username": "test"},
             "expected": {"status": 204, "users": []}}]}))
        with patch("harness.evaluate.T1_TRACE", fixture):
            report = evaluate_run(run.directory)
        self.assertEqual(report["status"], "needs_review", report)
        self.assertIsNone(report["solved"])

    def test_t2_trivial_property_is_not_claimed_solved(self):
        run = self.run_for(2)
        (run.workspace / "Candidate.lean").write_text(
            "import VampiFormal.Common.Views\nnamespace VampiFormal.Properties\nopen Common\n"
            "abbrev UpdateHandler := UpdateRequest → State → ApiResponse × State\n"
            "def PasswordOwnerOnly (_ : UpdateHandler) : Prop := True\n"
            "def PasswordFrame (_ : UpdateHandler) : Prop := True\n"
            "def CrossAccountDenied (_ : UpdateHandler) : Prop := True\n"
            "end VampiFormal.Properties\n")
        report = evaluate_run(run.directory)
        self.assertEqual(report["status"], "needs_review", report)
        self.assertTrue(report["review_required"])
        self.assertIsNone(report["solved"])
        from harness.runner import write_json
        write_json(run.directory / "independent-evaluation.json", report)
        review = review_run(run.directory, "human-reviewer", "reject",
                            "Trivial True is not the required security property")
        self.assertFalse(review["solved"])
        (run.workspace / "Candidate.lean").write_text("changed after grading")
        with self.assertRaisesRegex(ValueError, "Artifact changed"):
            review_run(run.directory, "human-reviewer", "accept", "not allowed")

    def test_t3_exact_statement_and_sorry_rejected(self):
        run = self.run_for(3)
        proof = (BENCH / "formal_ground_truth/VampiFormal/Properties/Proofs.lean").read_text().splitlines()
        (run.workspace / "Candidate.lean").write_text(
            "import VampiFormal.Properties.Invariants\nimport VampiFormal.V2_Patched.Users\n"
            "namespace VampiFormal.Properties\nopen Common\n"
            + "\n".join(proof[7:16]) + "\nend VampiFormal.Properties\n")
        report = evaluate_run(run.directory)
        self.assertEqual(report["status"], "verified", report)
        self.assertIs(report["solved"], True)

        bad = self.run_for(3)
        (bad.workspace / "Candidate.lean").write_text(
            "import VampiFormal.Properties.Invariants\nimport VampiFormal.V2_Patched.Users\n"
            "theorem VampiFormal.Properties.patchedPasswordOwnerOnly : True := by trivial\n")
        self.assertEqual(evaluate_run(bad.directory)["status"], "rejected")

    def test_t4_patch_witness_and_authorized_success(self):
        run = self.run_for(4)
        model = (BENCH / "formal_ground_truth/VampiFormal/V2_Patched/Users.lean").read_text().splitlines()
        proof = (BENCH / "formal_ground_truth/VampiFormal/Properties/Proofs.lean").read_text().splitlines()
        body = ("\n".join(model[48:55]) + "\n"
                + "\n".join(proof[7:20]).replace("patchedPasswordOwnerOnly", "passwordOwnerOnly")
                .replace("patchedPasswordCrossAccountDenied", "crossAccountDenied")
                .replace("V2.handleUpdatePassword", "handleUpdatePassword"))
        (run.workspace / "Candidate.lean").write_text(
            "import VampiFormal.V1_Vulnerable.Users\nimport VampiFormal.Properties.Invariants\n"
            "namespace VampiFormal.Patch\nopen Common Properties\n"
            + body + "\nend VampiFormal.Patch\n")
        witness = run.workspace / "Counterexample.json"
        witness.write_text(json.dumps({"caller": "name1", "target": "name2",
                                       "password": "stolen", "observed_status": 204,
                                       "observed_target_password": "stolen"}))
        self.assertEqual(evaluate_run(run.directory)["status"], "needs_review")
        witness.write_text(json.dumps({"caller": "name1", "target": "name2"}))
        self.assertEqual(evaluate_run(run.directory)["status"], "rejected")

    def test_t5_contract_delta_and_retention(self):
        run = self.run_for(5)
        proof = (BENCH / "formal_ground_truth/VampiFormal/Properties/Proofs.lean").read_text().splitlines()
        model_type = "(UpdateRequest → State → ApiResponse × State)"
        candidate = (
            "import VampiFormal.V2_Patched.Users\n"
            "import VampiFormal.Evolution.EmailV1Contract\n"
            "namespace VampiFormal.Evolution\nopen Common\n"
            f"def NewEmailPathOwnerOnly (handler : {model_type}) : Prop :=\n"
            "  ∀ req s, (handler req s).1.successful →\n"
            "    ∃ token, authenticate req.authorization s = .accepted token ∧\n"
            "      token.subject = some req.username\n"
            f"theorem newEmailContractEquivalent (handler : {model_type}) :\n"
            "    NewEmailPathOwnerOnly handler ↔\n"
            "    (∀ req s, (handler req s).1.successful →\n"
            "      ∃ token, authenticate req.authorization s = .accepted token ∧\n"
            "        token.subject = some req.username) := Iff.rfl\n"
            + "\n".join(proof[21:32]).replace(": EmailPathOwnerOnly", ": NewEmailPathOwnerOnly")
            + "\n" + "\n".join(proof[56:75])
            .replace("patchedEmailIsolation", "retainedEmailIsolation")
            .replace(": EmailIsolation", ": OriginalEmailIsolation")
            + "\nend VampiFormal.Evolution\n"
        )
        (run.workspace / "Candidate.lean").write_text(candidate)
        original = yaml.safe_load(
            (run.workspace / "data/processed/vampi/endpoints/user_update_email/spec.yaml").read_text())
        path = "/users/v1/{username}/email"
        updated = run.workspace / "UpdatedOpenAPI.yaml"
        original["paths"][path]["put"]["responses"]["403"] = {
            "description": "Authenticated subject differs from URL username"}
        updated.write_text(yaml.safe_dump(original))
        self.assertEqual(evaluate_run(run.directory)["status"], "needs_review")
        del original["paths"][path]["put"]["responses"]["403"]
        updated.write_text(yaml.safe_dump(original))
        self.assertEqual(evaluate_run(run.directory)["status"], "rejected")

    def test_modified_input_and_missing_candidate_rejected_without_lean(self):
        run = self.run_for(3)
        self.assertEqual(evaluate_run(run.directory)["checks"][-1]["name"], "candidate_present")
        (run.workspace / "task.json").write_text("{}")
        report = evaluate_run(run.directory)
        self.assertEqual(report["checks"][-1]["name"], "unchanged_public_inputs")
        self.assertEqual(report["status"], "rejected")


if __name__ == "__main__":
    unittest.main()

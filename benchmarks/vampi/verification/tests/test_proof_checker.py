"""Integration tests for the actual candidate CLI, Lean kernel and dependency audit.

Run from repository root:
    python -m unittest discover -s benchmarks/vampi/verification/tests -v
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

WORKSPACE = Path(__file__).resolve().parents[4]
CHECKER = Path(__file__).resolve().parents[1] / "evaluators/proof_checker.py"


class ProofCheckerTests(unittest.TestCase):
    def check_source(self, source, expected, *options, contains=None):
        with tempfile.TemporaryDirectory(prefix="candidate-proof-") as directory:
            candidate = Path(directory) / "candidate.lean"
            candidate.write_text(source, encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(CHECKER), str(candidate), *options],
                cwd=WORKSPACE, text=True, capture_output=True, timeout=90,
            )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        if contains:
            self.assertIn(contains, result.stdout + result.stderr)
        return result

    def test_original_anonymous_sorry_returns_failure(self):
        self.check_source("example : True := by sorry\n", 1, contains="sorryAx")

    def test_anonymous_valid_proof_is_audited(self):
        self.check_source("example (n : Nat) : n = n := by rfl\n", 0, contains="PASS")

    def test_named_sorry(self):
        self.check_source("theorem unfinished : True := by sorry\n", 1, contains="sorryAx")

    def test_admit(self):
        self.check_source("theorem unfinished : True := by admit\n", 1, contains="sorryAx")

    def test_comments_and_strings_do_not_cause_false_rejection(self):
        self.check_source(
            '-- sorry admit axiom\n/- nested /- sorry -/ comment -/\n'
            'def text : String := "sorry admit axiom"\n'
            'theorem complete : True := by trivial\n', 0,
        )

    def test_namespaced_target_and_section_assumptions(self):
        self.check_source(
            "namespace Candidate\nsection\nvariable (P : Prop) (h : P)\ninclude h\n"
            "theorem identity : P := h\nend\nend Candidate\n",
            0, "--theorem", "Candidate.identity",
        )

    def test_unused_axiom_is_rejected(self):
        self.check_source(
            "axiom shortcut : False\ntheorem complete : True := by trivial\n",
            1, contains="introduced an axiom",
        )

    def test_private_axiom_is_rejected(self):
        self.check_source(
            "private axiom shortcut : False\ntheorem complete : True := by trivial\n",
            1, contains="introduced an axiom",
        )

    def test_direct_sorry_axiom_cannot_bypass_audit(self):
        self.check_source("theorem shortcut : False := sorryAx False true\n", 1, contains="sorryAx")

    def test_unused_private_bad_proof_is_rejected(self):
        self.check_source(
            "private theorem shortcut : False := by sorry\n"
            "theorem complete : True := by trivial\n", 1, contains="sorryAx",
        )

    def test_opaque_helper_is_audited(self):
        self.check_source(
            "opaque shortcut : False := by sorry\n"
            "theorem complete : False := shortcut\n", 1, contains="sorryAx",
        )

    def test_imported_axiom_dependency_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="proof-helper-") as directory:
            helper = Path(directory) / "UntrustedProofHelper.lean"
            helper.write_text("axiom shortcut : False\n", encoding="utf-8")
            compiled = subprocess.run(
                ["lake", "env", "lean", "--root", directory, "-o", str(helper.with_suffix(".olean")), str(helper)],
                cwd=WORKSPACE, text=True, capture_output=True, timeout=90,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            candidate = Path(directory) / "candidate.lean"
            candidate.write_text(
                "import UntrustedProofHelper\ntheorem complete : False := shortcut\n",
                encoding="utf-8",
            )
            environment = dict(os.environ)
            environment["LEAN_PATH"] = directory + os.pathsep + environment.get("LEAN_PATH", "")
            result = subprocess.run(
                [sys.executable, str(CHECKER), str(candidate)], cwd=WORKSPACE,
                env=environment, text=True, capture_output=True, timeout=90,
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("Forbidden dependency shortcut", result.stdout + result.stderr)

    def test_native_decide_extra_axiom_is_rejected(self):
        self.check_source(
            "import Lean\ntheorem computed : 1 + 1 = 2 := by native_decide\n",
            1, contains="Forbidden dependency",
        )

    def test_standard_classical_proof_is_allowed(self):
        self.check_source(
            "import Lean\ntheorem classical_ok (P : Prop) : P ∨ ¬P := Classical.em P\n", 0,
        )

    def test_missing_target_is_rejected(self):
        self.check_source(
            "theorem complete : True := by trivial\n", 1,
            "--theorem", "Candidate.missing", contains="Missing candidate theorem",
        )

    def test_imported_target_does_not_count_as_candidate_proof(self):
        self.check_source(
            "import Lean\ntheorem complete : True := by trivial\n", 1,
            "--theorem", "Classical.em", contains="Target is imported",
        )

    def test_empty_file_is_not_a_proof(self):
        self.check_source("-- sorry in a comment is not a proof\n", 1, contains="at least one theorem")

    def test_import_only_file_is_not_a_proof(self):
        self.check_source("import Lean\n", 1, contains="at least one theorem")

    def test_definition_only_file_is_not_a_proof(self):
        self.check_source("def value : Nat := 1\n", 1, contains="at least one theorem")

    def test_kernel_bypass_option_is_rejected(self):
        self.check_source(
            "set_option debug.skipKernelTC true\ntheorem complete : True := by trivial\n",
            1, contains="cannot set debug.skipKernelTC",
        )

    def test_exit_cannot_hide_unchecked_tail(self):
        self.check_source(
            "theorem complete : True := by trivial\n#exit\ntheorem bad : False := by sorry\n",
            1, contains="Early exit",
        )

    def test_lean_errors_are_rejected(self):
        self.check_source("theorem bad : False := missing_symbol\n", 1, contains="failed Lean")

    def test_timeout_is_rejected(self):
        self.check_source("theorem complete : True := by trivial\n", 1, "--timeout", "0.001", contains="timed out")

    def test_usage_missing_file_and_invalid_timeout_exit_codes(self):
        for arguments, expected in [([], 2), (["/nonexistent/proof.lean"], 1),
                                    (["/nonexistent/proof.lean", "--timeout", "0"], 2),
                                    (["/nonexistent/proof.lean", "--timeout", "nan"], 2),
                                    (["/nonexistent/proof.lean", "--timeout", "inf"], 2)]:
            with self.subTest(arguments=arguments):
                result = subprocess.run(
                    [sys.executable, str(CHECKER), *arguments], cwd=WORKSPACE,
                    text=True, capture_output=True, timeout=90,
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

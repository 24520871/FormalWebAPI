"""Public T1 smoke gate tests; no private traces or reference models."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from harness.public_preflight import PUBLIC_CASES, check_t1
from harness.tasks import ROOT


class PublicPreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="public-t1-smoke-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("lakefile.lean", "lake-manifest.json", "lean-toolchain"):
            if name == "lakefile.lean":
                (self.root / name).write_text('import Lake\nopen Lake DSL\npackage «webapi-lean-bench»\n')
            else:
                shutil.copyfile(ROOT / name, self.root / name)

    def test_declined_check_never_runs_candidate(self):
        with patch("harness.public_preflight._run") as execute:
            ok, detail = check_t1(self.root, lambda _: False, 60)
        self.assertFalse(ok)
        self.assertIn("not approved", detail)
        execute.assert_not_called()

    def test_rejects_invalid_json_from_compiling_stub(self):
        if not shutil.which("lake"):
            self.skipTest("Lean/Lake not installed")
        (self.root / "Candidate.lean").write_text(
            'def handle (_ : String) : String := "{}"\n')
        ok, detail = check_t1(self.root, lambda _: True, 90)
        self.assertFalse(ok)
        self.assertIn("expected status:int, body, users:list", detail)

    def test_public_cases_can_pass_without_private_evaluator(self):
        (self.root / "Candidate.lean").write_text("-- mocked Lean runtime in this test\n")
        observed = []

        def fake_run(argv, root, deadline):
            observed.append(argv)
            if "-o" in argv:
                return True, ""
            request = json.loads(Path(argv[-1]).read_text())
            case = next(case for case in PUBLIC_CASES
                        if case[1] == request["body"] and case[2] == request["authorization"])
            return True, json.dumps({"status": case[3], "body": None,
                                     "users": case[4]}) + "\n"

        with patch("harness.public_preflight._run", side_effect=fake_run):
            ok, detail = check_t1(self.root, lambda _: True, 90)
        self.assertTrue(ok, detail)
        self.assertEqual(len(observed), 1 + len(PUBLIC_CASES))

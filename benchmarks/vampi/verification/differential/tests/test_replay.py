"""Synthetic replay tests; no Flask, model-generated Lean, or external oracle is run."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import inputs  # noqa: E402
import run as verifier  # noqa: E402


class ReplayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.input_file = self.root / "synthetic.jsonl"
        self.input_file.write_text(json.dumps({
            "api": "vampi", "endpoint": "home", "name": "one",
            "method": "GET", "path": "/", "fixture": {"users": [], "books": []},
        }) + "\n", encoding="utf-8")
        self.cases = [{**case, "endpoint": verifier.resolve(case)["endpoint"],
                       "function": verifier.resolve(case)["function"]}
                      for case in inputs.load([self.input_file])]
        expected = {"response": {"status": 200, "body": ["json", {"ok": True}]},
                    "state": {"users": [], "books": []}}
        self.records = {
            "version": 1, "cases_sha256": verifier.fingerprint(self.cases),
            "source_sha256": verifier.source_fingerprint(),
            "endpoints": {"home": {
                "evaluations": [[{**self.cases[0], "authorization": None},
                                 {"jwt": {}, "regex": {}, "sql": {}, "schema": [], "bind": []},
                                 100, True]],
                "expected": [expected], "names": [["synthetic:one", "even clock"]],
                "not_reached": 0,
            }},
        }
        self.record_file = self.root / "oracle.json"
        self.record_file.write_text(json.dumps(self.records), encoding="utf-8")

    def test_replay_skips_app_and_compares_lean_response(self):
        impl = self.root / "impl/home/Impl.lean"
        impl.parent.mkdir(parents=True)
        impl.write_text("-- synthetic marker only; mocked Lean runner\n", encoding="utf-8")
        result = self.root / "result.json"
        argv = ["run.py", "--inputs", str(self.input_file), "--only", "home",
                "--oracle-records", str(self.record_file),
                "--impl-dir", str(impl.parent.parent), "--out", str(result)]
        lean = {0: {"response": {"status": 200, "json": {"ok": True}},
                    "state": {"users": [], "books": []}}}
        with patch.object(sys, "argv", argv), patch.object(verifier, "App",
                side_effect=AssertionError("replay must not start Flask")), patch.object(
                    verifier.lean_side, "run", return_value=(lean, "")) as run_lean:
            self.assertEqual(verifier.main(), 0)
        self.assertEqual(run_lean.call_count, 1)
        self.assertEqual(json.loads(result.read_text())["home"]["passed"], 1)

    def test_replay_rejects_mismatched_inputs_or_source(self):
        self.records["cases_sha256"] = "wrong"
        self.record_file.write_text(json.dumps(self.records), encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "do not match"):
            verifier.load_oracle_records(self.record_file, self.cases, ["home"])
        self.records["cases_sha256"] = verifier.fingerprint(self.cases)
        self.records["source_sha256"] = "wrong"
        self.record_file.write_text(json.dumps(self.records), encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "do not match"):
            verifier.load_oracle_records(self.record_file, self.cases, ["home"])


if __name__ == "__main__":
    unittest.main()

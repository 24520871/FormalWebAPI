"""Tests for P3 (pipeline/scripts/hidden.py): validator, isolation guard, repair loop.

The answers used here are SYNTHETIC fixtures built by code (placeholder conditions, framework evidence): they
exercise the validator and the orchestration, they are not hidden-behaviour analyses and not dataset content.
Run: python -m unittest discover -s pipeline/tests -v
"""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline" / "scripts"))
import hidden as H      # noqa: E402

SAMPLES = ["spring-rest-example", "http-patch-spring", "blogapi-AlbumController"]


def synthetic(s: H.Sample) -> dict:
    first = next(iter(s.sources))
    return {
        "schema": "hidden/v1",
        "endpoints": [{
            "endpoint": h["endpoint"], "handler": h["lean"],
            "auth": {"required": "unknown", "mechanism": "unknown", "roles": [], "unauthenticated_status": None,
                     "forbidden_status": None, "evidence": []},
            "checks_in_order": [{"kind": "other", "condition": "synthetic placeholder", "status": 400,
                                 "evidence": {"file": "framework", "line": 0}}],
            "status_codes": [{"status": 200, "when": "synthetic placeholder", "source": "handler",
                              "evidence": {"file": first, "line": 1}}],
            "state_effects": [{"target": s.state_fields[0], "op": "read", "indirect": False, "note": "",
                               "evidence": {"file": first, "line": 1}}],
            "external": [],
        } for h in s.handlers],
        "global": [],
        "dependency_corrections": [],
        "assumptions": ["synthetic test fixture"],
    }


class ValidatorTest(unittest.TestCase):
    def test_synthetic_answer_is_valid(self):
        for name in SAMPLES:
            s = H.Sample(name)
            self.assertEqual(H.validate(synthetic(s), s), [], name)

    def assertError(self, mutate, needle, sample="http-patch-spring"):
        s = H.Sample(sample)
        h = synthetic(s)
        mutate(h, s)
        errs = H.validate(h, s)
        self.assertTrue(any(needle in e for e in errs), f"expected an error containing {needle!r}, got {errs}")

    def test_unknown_handler(self):
        self.assertError(lambda h, s: h["endpoints"][0].update(handler="nope"), "is not one of")

    def test_missing_handler(self):
        self.assertError(lambda h, s: h["endpoints"].pop(), "handlers not covered")

    def test_duplicate_handler(self):
        self.assertError(lambda h, s: h["endpoints"].append(copy.deepcopy(h["endpoints"][0])), "more than once")

    def test_wrong_endpoint_for_handler(self):
        self.assertError(lambda h, s: h["endpoints"][0].update(endpoint="GET /elsewhere"), "endpoint must be")

    def test_state_target_must_be_a_state_field(self):
        self.assertError(lambda h, s: h["endpoints"][0]["state_effects"][0].update(target="CONTACTS"), "is not a State field")

    def test_evidence_line_out_of_range(self):
        self.assertError(lambda h, s: h["endpoints"][0]["status_codes"][0]["evidence"].update(line=10 ** 6), "is outside")

    def test_evidence_unknown_file(self):
        self.assertError(lambda h, s: h["endpoints"][0]["status_codes"][0]["evidence"].update(file="source/X.java"),
                         "is not one of the given source files")

    def test_framework_evidence_line_zero(self):
        self.assertError(lambda h, s: h["endpoints"][0]["checks_in_order"][0]["evidence"].update(line=3), "line 0")

    def test_bad_enum(self):
        self.assertError(lambda h, s: h["endpoints"][0]["state_effects"][0].update(op="upsert"), "is not one of")

    def test_bad_status(self):
        self.assertError(lambda h, s: h["endpoints"][0]["status_codes"][0].update(status=700), "100..599")

    def test_bool_is_not_a_status(self):
        self.assertError(lambda h, s: h["endpoints"][0]["status_codes"][0].update(status=True), "100..599")

    def test_global_unknown_endpoint(self):
        self.assertError(lambda h, s: h["global"].append({"kind": "other", "description": "x", "affects": ["GET /x"],
                                                          "evidence": {"file": "framework", "line": 0}}), "unknown endpoint ids")

    def test_dependency_correction_unknown_file(self):
        self.assertError(lambda h, s: h["dependency_corrections"].append(
            {"action": "add", "from": "source/A.java", "to": "source/B.java", "kind": "calls"}), "is not one of the given source files")

    def test_wrong_schema(self):
        self.assertError(lambda h, s: h.update(schema="hidden/v0"), "schema must be")


class IsolationTest(unittest.TestCase):
    def test_messages_pass_the_guard(self):
        for name in SAMPLES:
            s = H.Sample(name)
            msgs, _ = H.build_messages(s)
            H.assert_isolated(msgs, H.forbidden_texts(s))

    def test_spec_hint_is_caught(self):
        s = H.Sample("blogapi-AlbumController")
        forb = H.forbidden_texts(s)
        hints = [v for k, v in forb.items() if k.startswith("workflows.csv")]
        self.assertTrue(hints, "blogapi has workflows with suggested_properties")
        msgs, _ = H.build_messages(s)
        msgs[1]["content"] += "\n" + hints[0]
        with self.assertRaises(AssertionError):
            H.assert_isolated(msgs, forb)

    def test_spec_text_is_caught(self):
        s = H.Sample("spring-rest-example")
        msgs, _ = H.build_messages(s)
        fake_spec = "def Spec (step : State → Request → State × Response) : Prop := True -- FAKE_SPEC_MARKER"
        msgs[1]["content"] += fake_spec
        with self.assertRaises(AssertionError):
            H.assert_isolated(msgs, {"Spec.lean": fake_spec})


class RepairLoopTest(unittest.TestCase):
    """The model is replaced by a fake that first answers invalid JSON, then a synthetic valid answer."""

    def test_repair_then_valid(self):
        import convert
        name = "http-patch-spring"
        tmp = Path(tempfile.mkdtemp())
        try:
            shutil.copytree(ROOT / "raw" / name, tmp / name)
            good = synthetic(H.Sample(name, tmp))
            bad = copy.deepcopy(good)
            bad["endpoints"][0]["state_effects"][0]["target"] = "CONTACTS"
            answers = ["not json at all", "```json\n" + json.dumps(bad) + "\n```", "```json\n" + json.dumps(good) + "\n```"]
            seen = []

            class FakeLLM:
                def __init__(self, cfg, log_path):
                    pass

                def chat(self, model, messages, usage, tag):
                    seen.append((tag, messages[-1]["content"]))
                    usage.models.add("fake")
                    return answers[len(seen) - 1]

            real = convert.LLM
            convert.LLM = FakeLLM
            try:
                rc = H.run(name, ROOT / "pipeline" / "config.example.yaml", dry_run=False, raw_root=tmp)
            finally:
                convert.LLM = real
            self.assertEqual(rc, 0)
            self.assertEqual([t for t, _ in seen], ["hidden", "hidden_repair_1", "hidden_repair_2"])
            self.assertIn("not valid JSON", seen[1][1])
            self.assertIn("is not a State field", seen[2][1])
            out = json.loads((tmp / name / "hidden.json").read_text(encoding="utf-8"))
            self.assertTrue(out["provenance"]["valid"])
            self.assertEqual(out["provenance"]["repair_rounds"], 2)
            self.assertEqual(out["provenance"]["prompt_version"], "hidden_behavior/v1")
            self.assertFalse((ROOT / "raw" / name / "hidden.json").exists(), "test must not write into raw/")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

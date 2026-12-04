"""End-to-end test of pipeline v2 (pipeline/scripts/convert.py) with a FAKE model.

Every model answer here is a SYNTHETIC placeholder built by code (hidden.json skeleton, handler bodies returning
status 299, a trivial spec, a canned check verdict). The test exercises the wiring, the repair loops, the isolation
between sessions and the metadata row; it is not a translation, not a spec and not dataset content.
Needs `lake`; restores every file it touches and writes the row to a temporary dataset file.
Run: python -m unittest discover -s pipeline/tests -v
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline" / "scripts"))
sys.path.insert(0, str(ROOT / "pipeline" / "tests"))
import convert           # noqa: E402
import hidden as P3      # noqa: E402
import translate as P4   # noqa: E402
from test_hidden import synthetic   # noqa: E402

IMPL_MARKER = "Response.empty 299) -- synthetic impl"


@unittest.skipUnless(shutil.which("lake"), "needs lake")
class PipelineV2Test(unittest.TestCase):
    SAMPLE = "http-patch-spring"

    def test_end_to_end_with_fake_model(self):
        import yaml
        s = P3.Sample(self.SAMPLE)
        lean_dir = ROOT / "WebApiBench" / s.api
        impl_dir = lean_dir / "Impl"
        saved = {p: p.read_text(encoding="utf-8") for p in [impl_dir / "Handlers.lean"]}
        before_impl = set(impl_dir.iterdir())
        touched = [lean_dir / "Spec.lean", lean_dir / "Theorem.lean"] + \
                  [s.dir / n for n in ("hidden.json", "translation.json", "spec_check.md")]
        existed = {p: p.exists() for p in touched}
        self.assertFalse(any(existed.values()), f"test expects a clean sample: {existed}")
        tmp = Path(tempfile.mkdtemp())
        cfg = yaml.safe_load((ROOT / "pipeline" / "config.example.yaml").read_text(encoding="utf-8"))
        cfg["paths"]["dataset"] = str(tmp / "dataset.jsonl")
        cfg_path = tmp / "config.yaml"
        cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        units = {u["id"]: u for u in P4.plan_units(s) if u["action"] == "translate"}
        st = f"WebApiBench.{s.api}.State"
        seen = []

        class FakeLLM:
            def __init__(self, cfg, log_path):
                self.max_tokens = 1

            def chat(self, model, messages, usage, tag):
                seen.append((tag, model, "\n".join(m["content"] for m in messages)))
                usage.models.add("fake-model")
                if tag.startswith("hidden"):
                    return "```json\n" + json.dumps(synthetic(s)) + "\n```"
                if tag.startswith("translate_"):
                    u = units[tag.split("_")[1]]
                    lines = [f"def {u['class']}.placeholder : Nat := 0"]
                    lines += [f"def {h['lean']} (s : {st}) (_ : Request) (_ : PathParams) : {st} × Response := "
                              f"(s, {IMPL_MARKER}" for h in u["handlers"]]
                    return "```lean\n" + "\n".join(lines) + "\n```"
                if tag == "spec":
                    return "```lean\ndef Spec (step : State → Request → State × Response) : Prop := sorry\n```"
                if tag.startswith("spec_repair"):
                    return ("```lean\n-- synthetic placeholder spec\n"
                            "def Spec (step : State → Request → State × Response) : Prop :=\n"
                            "  ∀ s r, 100 ≤ (step s r).2.status\n```")
                if tag == "spec_check":
                    return "## Verdict\nPASS_WITH_WARNINGS synthetic placeholder"
                raise AssertionError(f"unexpected tag {tag}")

        real = convert.LLM
        convert.LLM = FakeLLM
        try:
            args = SimpleNamespace(api=self.SAMPLE, offline=False, refresh=False, redo=False)
            rc = convert.run_v2(args, cfg_path)
            rows = [json.loads(l) for l in (tmp / "dataset.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(rc, 0, json.dumps(row, indent=1)[:3000])
            self.assertEqual(row["machine_status"], "complete")
            self.assertEqual(row["p4"]["translated_ok"], len(units))
            self.assertEqual(row["p4"]["stubbed_handlers"], [])
            self.assertTrue(row["p6"]["ok"] and not row["p6"]["stub"])
            self.assertTrue(row["spec"]["build"] and row["theorem_build"])
            self.assertEqual(row["spec"]["repair_rounds"], 1)          # `sorry` was rejected once
            self.assertEqual(row["spec_check_verdict"], "PASS_WITH_WARNINGS")
            self.assertEqual(row["models"]["model1_answered"], ["fake-model"])
            self.assertEqual(row["versions"]["prompts"],
                             {"hidden_behavior": "hidden_behavior/v1", "impl_translator": "impl_translator/v2",
                              "spec_writer": "spec_writer/v2", "spec_checker": "spec_checker/v1"})
            self.assertEqual(row["review_status"], "pending")
            # isolation: session A (spec) and Model 2 never saw the implementation nor hidden.json
            for tag, model, text in seen:
                if tag.startswith("spec"):
                    self.assertNotIn(IMPL_MARKER, text, tag)
                    self.assertNotIn('"schema": "hidden/v1"', text, tag)
                if tag == "spec_check":
                    self.assertEqual(model, cfg["models"]["model2"])
            # session B (P3/P4) never saw the spec
            spec_body = "∀ s r, 100 ≤ (step s r).2.status"
            self.assertTrue(all(spec_body not in text for tag, _, text in seen if not tag.startswith("spec")))
            self.assertTrue((lean_dir / "Theorem.lean").exists())
        finally:
            convert.LLM = real
            for p in set(impl_dir.iterdir()) - before_impl:
                p.unlink()
            for p, txt in saved.items():
                p.write_text(txt, encoding="utf-8")
            for p in touched:
                if not existed[p]:
                    p.unlink(missing_ok=True)
            (s.dir / "check.json").unlink(missing_ok=True)
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

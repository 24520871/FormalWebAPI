"""Tests for P4 (pipeline/scripts/translate.py).

Planning and prompt tests need no Lean. The orchestration test drives the whole unit loop (header, lake build,
forbidden constructs, handler contract, repair, Handlers.lean, P6) with a FAKE model that returns SYNTHETIC bodies
(placeholders returning status 299): it checks the machinery, it is not a translation and not dataset content.
It needs `lake` and restores every file it touches. Run: python -m unittest discover -s pipeline/tests -v
"""
import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline" / "scripts"))
sys.path.insert(0, str(ROOT / "pipeline" / "tests"))
import hidden as P3          # noqa: E402
import translate as T        # noqa: E402
from test_hidden import synthetic   # noqa: E402


class PlanTest(unittest.TestCase):
    def test_units_and_skips(self):
        s = P3.Sample("http-patch-spring")
        units = {u["class"]: u for u in T.plan_units(s)}
        self.assertEqual(units["ContactService"]["action"], "skip")            # interface implemented in the sample
        self.assertEqual(units["ContactMapper"]["action"], "translate")        # MapStruct: no implementation in source
        self.assertEqual(units["DefaultContactService"]["action"], "translate")
        ctrl = units["ContactController"]
        self.assertEqual(len(ctrl["handlers"]), 7)
        self.assertTrue({units[c]["id"] for c in ("ContactMapper", "PatchHelper", "DefaultContactService")} <= set(ctrl["imports"]))

    def test_repository_without_custom_methods_is_skipped(self):
        s = P3.Sample("spring-rest-example")
        units = {u["class"]: u for u in T.plan_units(s)}
        self.assertEqual(units["ProblemRepository"]["action"], "translate")    # has @Query methods
        self.assertTrue(all(u["action"] == "skip" for c, u in units.items() if c.endswith("Service") and "Impl" not in c))

    def test_prompts_are_isolated(self):
        for name in ("spring-rest-example", "http-patch-spring", "blogapi-AlbumController"):
            s = P3.Sample(name)
            units = T.plan_units(s)
            by_id = {u["id"]: u for u in units}
            for u in units:
                if u["action"] == "translate":
                    msgs, version = T.build_messages(s, u, by_id, dry_run=True)
                    self.assertEqual(version, "impl_translator/v2")
                    P3.assert_isolated(msgs, P3.forbidden_texts(s))

    def test_common_signatures_are_qualified(self):
        c = T.common_source()
        for name in ("def Table.save", "def Request.query?", "def JVal.int", "def Route.dispatch", "def parseNat?"):
            self.assertIn(name, c)
        self.assertNotIn("decEqJ", c)          # private helpers are not shown

    def test_extract_drops_header_lines(self):
        body = T.extract_lean("```lean\nimport Foo\nnamespace X\ndef a : Nat := 1\nend WebApiBench.X\n```")
        self.assertEqual(body.strip(), "def a : Nat := 1")


@unittest.skipUnless(shutil.which("lake"), "needs lake")
class OrchestrationTest(unittest.TestCase):
    SAMPLE = "http-patch-spring"

    def test_fake_model_repair_and_handlers(self):
        s = P3.Sample(self.SAMPLE)
        impl_dir = ROOT / "WebApiBench" / s.api / "Impl"
        handlers_p = impl_dir / "Handlers.lean"
        saved_handlers = handlers_p.read_text(encoding="utf-8")
        before = set(impl_dir.iterdir())
        hidden_p = s.dir / "hidden.json"
        had_hidden = hidden_p.exists()
        trans_p = s.dir / "translation.json"
        units = {u["id"]: u for u in T.plan_units(s) if u["action"] == "translate"}
        ctrl = next(u for u in units.values() if u["handlers"])
        st = f"WebApiBench.{s.api}.State"

        def good_body(u):
            lines = [f"def {u['class']}.placeholder : Nat := 0  -- synthetic test fixture"]
            for h in u["handlers"]:
                lines.append(f"def {h['lean']} (s : {st}) (_ : Request) (_ : PathParams) : {st} × Response := "
                             f"(s, Response.empty 299)")
            return "\n".join(lines)

        calls = []

        class FakeLLM:
            def __init__(self, cfg, log_path):
                pass

            def chat(self, model, messages, usage, tag):
                calls.append((tag, messages[-1]["content"]))
                usage.models.add("fake")
                uid = tag.split("_")[1]
                u = units[uid]
                if u is ctrl and tag.endswith(f"translate_{uid}"):
                    return "```lean\ndef broken : Nat := \"not a nat\"\n```"                 # type error
                if u is ctrl and tag.endswith("_repair_1"):
                    wrong = good_body(u).replace(f"(s : {st}) (_ : Request) (_ : PathParams)", f"(s : {st})", 1)
                    return "```lean\n" + wrong + "\n```"                                   # contract violated
                return "```lean\n" + good_body(u) + "\n```"

        try:
            if not had_hidden:
                hidden_p.write_text(json.dumps(synthetic(s)), encoding="utf-8")
            rc = T.run(self.SAMPLE, ROOT / "pipeline" / "config.example.yaml", dry_run=False, llm_factory=FakeLLM)
            report = json.loads(trans_p.read_text(encoding="utf-8"))
            rec = next(r for r in report["units"] if r["id"] == ctrl["id"])
            self.assertEqual(rc, 0, report)
            self.assertEqual(rec["status"], "ok")
            self.assertEqual(rec["rounds"], 2)
            self.assertIn("syntax", rec["labels_per_round"][0])
            self.assertIn("return_type_mismatch", rec["labels_per_round"][1])
            self.assertEqual(rec["labels_per_round"][2], [])
            self.assertIn("body line 1", calls[[t for t, _ in calls].index(f"translate_{ctrl['id']}_repair_1")][1])
            self.assertEqual(report["stubbed_handlers"], [])
            self.assertTrue(report["check"]["ok"])
            self.assertTrue(all(x["status"] == 299 for x in report["check"]["smoke"]))
            self.assertIn(T.HANDLERS_MARK, handlers_p.read_text(encoding="utf-8"))
        finally:
            for p in set(impl_dir.iterdir()) - before:
                p.unlink()
            handlers_p.write_text(saved_handlers, encoding="utf-8")
            if not had_hidden:
                hidden_p.unlink(missing_ok=True)
            trans_p.unlink(missing_ok=True)


    def test_failed_unit_blocks_dependents(self):
        """A unit that never builds is quarantined; units importing it are blocked; their handlers stay 501."""
        s = P3.Sample(self.SAMPLE)
        impl_dir = ROOT / "WebApiBench" / s.api / "Impl"
        handlers_p = impl_dir / "Handlers.lean"
        saved_handlers = handlers_p.read_text(encoding="utf-8")
        before = set(impl_dir.iterdir())
        hidden_p, trans_p = s.dir / "hidden.json", s.dir / "translation.json"
        had_hidden = hidden_p.exists()
        units = {u["id"]: u for u in T.plan_units(s) if u["action"] == "translate"}
        svc = next(u for u in units.values() if u["class"] == "DefaultContactService")
        ctrl = next(u for u in units.values() if u["handlers"])

        class FakeLLM:
            def __init__(self, cfg, log_path):
                pass

            def chat(self, model, messages, usage, tag):
                u = units[tag.split("_")[1]]
                if u is svc:
                    return "```lean\ndef nope : Nat := undefinedThing\n```"                # never builds
                return f"```lean\ndef {u['class']}.placeholder : Nat := 0  -- synthetic test fixture\n```"

        try:
            if not had_hidden:
                hidden_p.write_text(json.dumps(synthetic(s)), encoding="utf-8")
            rc = T.run(self.SAMPLE, ROOT / "pipeline" / "config.example.yaml", dry_run=False, llm_factory=FakeLLM)
            report = json.loads(trans_p.read_text(encoding="utf-8"))
            st = {r["id"]: r for r in report["units"]}
            self.assertEqual(rc, 1)
            self.assertEqual(st[svc["id"]]["status"], "failed")
            self.assertIn("missing_dep", st[svc["id"]]["labels_per_round"][-1])
            self.assertEqual(st[ctrl["id"]]["status"], "blocked")
            self.assertFalse(T.lean_path(s, svc).exists(), "failed unit must be quarantined")
            self.assertEqual(sorted(report["stubbed_handlers"]), sorted(h["lean"] for h in ctrl["handlers"]))
            self.assertIn("PLACEHOLDER", handlers_p.read_text(encoding="utf-8"))
            self.assertTrue(report["check"]["smoke"])                                  # the router still builds
            self.assertTrue(all(x["status"] == 501 for x in report["check"]["smoke"]))
        finally:
            for p in set(impl_dir.iterdir()) - before:
                p.unlink()
            handlers_p.write_text(saved_handlers, encoding="utf-8")
            if not had_hidden:
                hidden_p.unlink(missing_ok=True)
            trans_p.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()

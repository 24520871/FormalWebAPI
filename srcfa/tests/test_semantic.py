"""Unit tests with explicitly fake execution receipts; real workers have separate integration tests."""
from pathlib import Path
import tempfile
import unittest

from srcfa.analyzer.python_ast import analyze
from srcfa.config import Config, ROOT
from srcfa.executors.protocol import BuildResult, ExecutionEvidence
from srcfa.executors.sandbox_backend import parse_execution
from srcfa.schemas import CheckResult, ExecutionResult, ImplementationProposal, InputCase, ReturnOutcome, TypedValue
from srcfa.serialization import canonical_bytes, digest
from srcfa.storage.artifacts import ArtifactStore
from srcfa.tasks import load_task
from srcfa.testing.comparator import compare
from srcfa.testing.corpus import Corpus
from srcfa.testing.generator import argument_key, generate_initial, make_case, random_cases, typed
from srcfa.testing.shrink import proposals
from srcfa.testing.oracle import ReferenceOracle
from srcfa.verifier.policy import PolicyRejected, implementation
from srcfa.verifier.selection import select_non_regressing
from srcfa.verifier.semantic import SemanticVerifier
from srcfa.verifier.reports import TranslationReport


class UnitFakeBackend:
    """Fixture-specific unit fake; never imported by production modules."""
    def __init__(self, root):
        self.loaded = load_task(ROOT / "benchmarks/pure/access/task.yaml")
        self.analysis = analyze(self.loaded)
        self.config = Config(schema_version=1)
        self.template_digest, self.lock = digest(b"unit-template"), {"image": "unit-only"}
        self.store = ArtifactStore.create(root)
        self.store.snapshot_task(self.loaded)
        self.unresolved = False
        self.flaky = False
        self.calls = 0

    def returned(self, case, value):
        return ExecutionEvidence(schema_version=1, runtime_version="unit-fake",
               result=ExecutionResult(schema_version=1, case_id=case.case_id, status="OK",
               outcome=ReturnOutcome(kind="RETURN", value=TypedValue(type="Bool", value=value))))

    def reference(self, case):
        self.calls += 1
        if self.unresolved:
            return ExecutionEvidence(schema_version=1, result=ExecutionResult(schema_version=1, case_id=case.case_id, status="TIMEOUT"))
        value = case.args[2].value or case.args[0].value == case.args[1].value
        return self.returned(case, not value if self.flaky and self.calls % 2 else value)

    def execute(self, workspace_id, case):
        value = (case.args[2].value and case.args[0].value == case.args[1].value if workspace_id == "AND" else
                 False if workspace_id == "FALSE" else case.args[2].value or case.args[0].value == case.args[1].value)
        return self.returned(case, value)


class SemanticUnitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.backend = UnitFakeBackend(Path(self.temp.name))
        self.verifier = SemanticVerifier(self.backend)

    def candidate(self, name):
        candidate = self.backend.store.add_candidate(ImplementationProposal(schema_version=1, kind="implementation", base_candidate_id=None, lean_body=name),
                    loaded=self.backend.loaded, toolchain_digest=digest(b"unit-toolchain"), template_digest=self.backend.template_digest,
                    model_revision="unit-only", prompt_version="unit.v1", iteration=0)
        passed = CheckResult(status="PASS")
        return candidate, BuildResult(schema_version=1, workspace_id=name, implementation_digest=candidate.implementation_digest,
                                      syntax=passed, interface=passed, audit=passed)

    def test_and_or_worked_fixture_has_two_confirmed_mismatches_and_exact_typed_results(self):
        wrong, build = self.candidate("AND")
        corpus = Corpus(self.backend.loaded.fixtures)
        report = self.verifier.evaluate(wrong, build, corpus)
        self.assertEqual((report.semantic.planned, report.semantic.matched, report.semantic.mismatched, report.semantic.unresolved), (4, 2, 2, 0))
        self.assertEqual(len(report.counterexamples), 2)
        self.assertTrue(all(c.source_location is None and c.suspected_target_location is None for c in report.counterexamples))
        right, build = self.candidate("OR")
        report = self.verifier.evaluate(right, build, corpus)
        self.assertEqual(report.semantic.matched, 4)
        self.assertNotEqual(report.status, "ACCEPTED_EMPIRICAL")
        self.assertEqual(report.assurance, "NONE")

    def test_complete_generated_and_adaptive_evidence_is_required_for_empirical_acceptance(self):
        generated = generate_initial(self.backend.loaded, self.backend.analysis, 11, 16)
        corpus = Corpus(generated)
        right, build = self.candidate("OR")
        dev = self.verifier.evaluate(right, build, corpus)
        self.assertEqual(dev.status, "DEV_PASS")
        for case in random_cases(self.backend.loaded, 99, 4, {argument_key(c) for c in generated}):
            corpus.add(case, regression=False)
        accepted = self.verifier.evaluate(right, build, corpus, adaptive_complete=True)
        self.assertEqual(accepted.status, "ACCEPTED_EMPIRICAL")
        self.assertEqual(accepted.assurance, "EMPIRICAL")
        self.assertEqual(accepted.formal.status, "NOT_RUN")

    def test_serialized_report_cannot_forge_pass_counts_or_error_agreement(self):
        generated = generate_initial(self.backend.loaded, self.backend.analysis, 11, 16)
        right, build = self.candidate("OR")
        accepted = self.verifier.evaluate(right, build, Corpus(generated), adaptive_complete=True)
        raw = accepted.model_dump(mode="json")
        raw["semantic"]["matched"] -= 1
        raw["semantic"]["unresolved"] += 1
        with self.assertRaises(ValueError):
            TranslationReport.model_validate(raw)
        raw = accepted.model_dump(mode="json")
        raw["cases"][0]["reference"]["result"] = {"schema_version": 1, "case_id": raw["cases"][0]["input"]["case_id"], "status": "INFRA_ERROR"}
        with self.assertRaises(ValueError):
            TranslationReport.model_validate(raw)
        raw = accepted.model_dump(mode="json")
        raw["adaptive_complete"] = False
        with self.assertRaises(ValueError):
            TranslationReport.model_validate(raw)

    def test_source_failures_and_nondeterminism_are_unresolved_never_matches(self):
        right, build = self.candidate("OR")
        self.backend.unresolved = True
        report = self.verifier.evaluate(right, build, Corpus(self.backend.loaded.fixtures), adaptive_complete=True)
        self.assertEqual(report.semantic.unresolved, 4)
        self.assertEqual(report.semantic.matched, 0)
        self.assertNotEqual(report.assurance, "EMPIRICAL")
        self.backend.unresolved = False
        self.backend.flaky = True
        report = self.verifier.evaluate(right, build, Corpus(self.backend.loaded.fixtures), adaptive_complete=True)
        self.assertEqual(report.semantic.unresolved, 4)
        self.assertEqual(len(report.counterexamples), 0)

    def test_reference_cache_replay_and_tamper_detection(self):
        case = self.backend.loaded.fixtures[0]
        first, cached = self.verifier.oracle.get(case)
        self.assertFalse(cached)
        self.assertEqual(self.backend.calls, 2)
        self.assertTrue(self.verifier.oracle.get(case)[1])
        self.assertEqual(self.backend.calls, 2)
        path = next((self.backend.store.run / "oracle").glob("*.json"))
        path.chmod(0o600)
        path.write_text("{}")
        with self.assertRaisesRegex(RuntimeError, "integrity"):
            self.verifier.oracle.get(case)

    def test_known_source_instability_survives_rechecks_case_renaming_and_resume(self):
        case = self.backend.loaded.fixtures[0]
        self.backend.flaky = True
        first, _ = self.verifier.oracle.get(case)
        self.assertNotEqual(first.result.status, "OK")
        self.backend.flaky = False
        executions = self.backend.calls
        second, _ = self.verifier.oracle.get(case)
        self.assertNotEqual(second.result.status, "OK")
        renamed = InputCase(schema_version=1, case_id="renamed-same-input", args=case.args)
        resumed = ReferenceOracle(self.backend)
        third, _ = resumed.get(renamed)
        self.assertNotEqual(third.result.status, "OK")
        self.assertEqual(third.result.case_id, renamed.case_id)
        self.assertEqual(self.backend.calls, executions)

    def test_cached_replay_failure_cannot_revert_to_success_on_the_next_candidate(self):
        case = self.backend.loaded.fixtures[0]
        self.verifier.oracle.get(case)
        self.verifier.oracle.cache_hits = 7
        self.backend.unresolved = True
        failed, _ = self.verifier.oracle.get(case)
        self.assertNotEqual(failed.result.status, "OK")
        self.backend.unresolved = False
        cached, _ = self.verifier.oracle.get(case)
        self.assertNotEqual(cached.result.status, "OK")

    def test_selection_rejects_losing_prior_matches_and_requires_common_corpus(self):
        corpus = Corpus(self.backend.loaded.fixtures)
        old, old_build = self.candidate("AND")
        challenger, new_build = self.candidate("FALSE")
        reports = {old.candidate_id: self.verifier.evaluate(old, old_build, corpus),
                   challenger.candidate_id: self.verifier.evaluate(challenger, new_build, corpus)}
        selected, reason = select_non_regressing(old.candidate_id, challenger.candidate_id, reports,
                                                 {old.candidate_id: "AND", challenger.candidate_id: "FALSE"})
        self.assertEqual((selected, reason), (old.candidate_id, "REGRESSION_REJECTED"))
        altered = reports[challenger.candidate_id].model_copy(update={"corpus_digest": digest(b"different-corpus")})
        with self.assertRaises(ValueError):
            select_non_regressing(old.candidate_id, challenger.candidate_id, {**reports, challenger.candidate_id: altered}, {})

    def test_shrunk_witness_is_replayed_and_preserves_original_provenance(self):
        wrong, build = self.candidate("AND")
        evidence = self.verifier.case("AND", self.backend.loaded.fixtures[1])
        original = self.verifier.witness(wrong.candidate_id, evidence)
        minimized = self.verifier.shrink("AND", wrong.candidate_id, evidence)
        self.assertEqual(minimized.category, original.category)
        self.assertEqual(minimized.original_case_id, original.input.case_id)
        self.assertTrue(self.verifier.case("AND", minimized.input).confirmed)
        self.assertGreaterEqual(len(self.verifier.counterexamples), 1)


class PolicyAndProtocolTests(unittest.TestCase):
    def setUp(self):
        self.loaded = load_task(ROOT / "benchmarks/pure/access/task.yaml")

    def test_structured_expression_parser_rejects_commands_names_shadowing_and_metaprogramming(self):
        for value in ("sorry", "axiom bad : False", "by decide", "import Lean", "IO.println true", "arg9",
                      "true\nend SRCFA.Generated", "true -- fake", "true\n#eval 1", "(fun x => x) true",
                      "unsafe def forged := true", "true /- comment -/", "arg0 : Nat"):
            with self.subTest(value=value), self.assertRaises(PolicyRejected):
                implementation(value, self.loaded.task.interface)
        generated = implementation("if arg2 then true else arg0 == arg1", self.loaded.task.interface)
        self.assertIn("def canAccess (arg0 : Int)", generated)
        self.assertIn("if arg2 then true else (arg0 == arg1)", generated)

    def test_missing_timeout_wrong_id_extra_stdout_or_infra_results_are_never_accepted(self):
        case = self.loaded.fixtures[0]
        good = ExecutionResult(schema_version=1, case_id=case.case_id, status="OK", outcome=ReturnOutcome(kind="RETURN", value=TypedValue(type="Bool", value=True)))
        raw = {"ok": True, "exit_code": 0, "stdout": good.model_dump_json() + "\n", "stderr": ""}
        self.assertEqual(parse_execution(raw, case, "Bool", 16384, reference=False).result.status, "OK")
        for change, expected in (({"stdout": raw["stdout"] + "{}\n"}, "PROTOCOL_ERROR"),
                                 ({"exit_code": 124, "ok": False}, "TIMEOUT"),
                                 ({"stdout_truncated": True}, "PROTOCOL_ERROR"),
                                 ({"stderr": "unexpected"}, "PROTOCOL_ERROR"),
                                 ({"exit_code": None}, "INFRA_ERROR"),
                                 ({"stdout": raw["stdout"].replace(case.case_id, "wrong-id")}, "PROTOCOL_ERROR")):
            with self.subTest(change=change):
                self.assertEqual(parse_execution({**raw, **change}, case, "Bool", 16384, reference=False).result.status, expected)
        failed = ExecutionResult(schema_version=1, case_id=case.case_id, status="INFRA_ERROR")
        self.assertEqual(compare(failed, failed).code, "SOURCE_UNRESOLVED")

    def test_unicode_line_separators_inside_json_strings_are_not_protocol_frames(self):
        import json
        case = make_case([typed("String", "\u0085\u2028\u2029")])
        result = ExecutionResult(schema_version=1, case_id=case.case_id, status="OK",
                                 outcome=ReturnOutcome(kind="RETURN", value=typed("String", "\u0085\u2028\u2029")))
        frame = json.dumps(result.model_dump(mode="json"), ensure_ascii=False) + "\n"
        raw = {"ok": True, "exit_code": 0, "stdout": frame, "stderr": ""}
        self.assertEqual(parse_execution(raw, case, "String", 16384, reference=False).result.status, "OK")

    def test_generation_is_reproducible_domain_preserving_and_corpus_is_monotonic(self):
        analysis = analyze(self.loaded)
        fixed = generate_initial(self.loaded, analysis, 11, 16)
        self.assertEqual(fixed, generate_initial(self.loaded, analysis, 11, 16))
        self.assertEqual(len(fixed), 16)
        self.assertTrue(any(int(c.args[0].value) < 0 for c in fixed))
        self.assertTrue(any(abs(int(c.args[1].value)) > 2**63 for c in fixed))
        corpus = Corpus(fixed)
        old = {argument_key(c) for c in corpus.cases()}
        case = make_case([typed("Int", -99999), typed("Int", 99999), typed("Bool", True)])
        self.assertTrue(corpus.add(case, regression=True))
        self.assertFalse(corpus.add(case, regression=True))
        self.assertTrue(old < {argument_key(c) for c in corpus.cases()})
        self.assertTrue(all(tuple(v.type for v in c.args) == self.loaded.task.interface.input_types for c in proposals(case)))

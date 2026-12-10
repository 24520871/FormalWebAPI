"""M3 semantic gates measured using original Python and actual isolated Lean."""
import os
from pathlib import Path
import unittest

from srcfa.analyzer.python_ast import analyze
from srcfa.config import Config, ROOT, VerifierConfig
from srcfa.executors.sandbox_backend import RealSandboxBackend
from srcfa.schemas import ImplementationProposal
from srcfa.serialization import digest
from srcfa.storage.artifacts import ArtifactStore, write_once
from srcfa.storage.run import identities
from srcfa.serialization import canonical_bytes
from srcfa.tasks import load_task
from srcfa.testing.corpus import Corpus
from srcfa.testing.generator import generate_initial, make_case, typed
from srcfa.verifier.semantic import SemanticVerifier


@unittest.skipUnless(os.environ.get("RUN_SRCFA_INTEGRATION") == "1", "opt-in real M3 semantic tests")
class SemanticIntegrationTests(unittest.TestCase):
    def check(self, task_path, bodies, callback):
        loaded = load_task(ROOT / task_path)
        analysis = analyze(loaded)
        self.assertFalse(analysis.unsupported_features)
        config = Config(schema_version=1, verifier=VerifierConfig(fixed_dev_cases=12, adaptive_case_budget=0, shrink_executions=0))
        store = ArtifactStore.create(ROOT / "results/raw_outputs/srcfa")
        store.snapshot_task(loaded)
        with RealSandboxBackend(store, loaded, analysis, config) as backend:
            verifier = SemanticVerifier(backend)
            corpus = Corpus(generate_initial(loaded, analysis, 11, 12))
            reports = []
            for body in bodies:
                candidate = store.add_candidate(ImplementationProposal(schema_version=1, kind="implementation", base_candidate_id=None, lean_body=body),
                            loaded=loaded, toolchain_digest=identities(loaded, config, None)["toolchain_digest"], template_digest=backend.template_digest,
                            model_revision="explicit-integration-fixture", prompt_version="integration.v1", iteration=0)
                build = backend.build(body)
                self.assertEqual(build.interface.status, "PASS", build)
                report = verifier.evaluate(candidate, build, corpus, adaptive_complete=True)
                reports.append(report)
                write_once(store.run, "reports/" + candidate.candidate_id[7:] + ".json", canonical_bytes(report))
                backend.cleanup(build.workspace_id)
            callback(reports)

    def test_boundary_mismatch_and_original_source_branch_denominator(self):
        def verify(reports):
            wrong, correct = reports
            self.assertGreater(wrong.semantic.mismatched, 0)
            self.assertTrue(any(c.input.args[0].value == "0" for c in wrong.counterexamples))
            self.assertEqual((correct.coverage.source_branches_hit, correct.coverage.source_branches_total), (2, 2))
            self.assertEqual(correct.status, "ACCEPTED_EMPIRICAL")
            self.assertTrue(all(o.status == "SATISFIED_ON_TESTS" for o in correct.obligations))
        self.check("benchmarks/pure/threshold/task.yaml", ["decide (arg0 > 0)", "decide (arg0 >= 0)"], verify)

    def test_negative_and_large_integer_domain_cannot_be_replaced_with_nat_behavior(self):
        def verify(reports):
            wrong, correct = reports
            self.assertGreater(wrong.semantic.mismatched, 0)
            self.assertTrue(any(int(c.input.args[0].value) < 0 for c in wrong.counterexamples))
            self.assertEqual(correct.status, "ACCEPTED_EMPIRICAL")
            self.assertTrue(any(abs(int(c.input.args[0].value)) > 2**63 for c in correct.cases))
        self.check("benchmarks/pure/signed/task.yaml", ["if arg0 < 0 then 0 else arg0", "if arg0 < 0 then -arg0 else arg0"], verify)

    def test_unicode_control_characters_and_empty_strings_round_trip(self):
        self.check("benchmarks/pure/string_identity/task.yaml", ["arg0"], lambda reports: self.assertEqual(reports[0].status, "ACCEPTED_EMPIRICAL"))

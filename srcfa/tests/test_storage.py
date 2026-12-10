import os
from pathlib import Path
import tempfile
import unittest

import yaml

from srcfa.config import ROOT
from srcfa.schemas import Candidate, ImplementationProposal
from srcfa.serialization import canonical_bytes, digest, parse_json, safe_read
from srcfa.storage.artifacts import ArtifactStore, DuplicateCandidate, write_once
from srcfa.storage.audit import append_event, verify_events
from srcfa.tasks import load_task


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.loaded = load_task(ROOT / "benchmarks/pure/access/task.yaml")
        self.store = ArtifactStore.create(self.root / "runs")
        self.store.snapshot_task(self.loaded)

    def candidate(self, body="true", parent=None, **changes):
        proposal = ImplementationProposal(schema_version=1, kind="implementation", base_candidate_id=parent, lean_body=body)
        kwargs = {"loaded": self.loaded, "toolchain_digest": digest(b"toolchain"),
                  "template_digest": digest(b"template"), "model_revision": "unit-test-revision",
                  "prompt_version": "translation.v1", "iteration": 0}
        return self.store.add_candidate(proposal, **{**kwargs, **changes})

    def test_snapshot_is_exact_private_and_write_once(self):
        self.store.verify_task(self.loaded)
        self.assertEqual(self.store.run.stat().st_mode & 0o777, 0o700)
        for path in self.store.run.rglob("*"):
            if path.is_file():
                self.assertEqual(path.stat().st_mode & 0o777, 0o400)
        before = safe_read(self.store.run, "inputs/source/source.py")
        with self.assertRaises(FileExistsError):
            write_once(self.store.run, "inputs/source/source.py", b"overwritten")
        self.assertEqual(safe_read(self.store.run, "inputs/source/source.py"), before)

    def test_candidate_context_identity_and_non_overwriting_lineage(self):
        initial = self.candidate("admin && (u == o)")
        repaired = self.candidate("admin || (u == o)", initial.candidate_id, iteration=1)
        self.assertEqual(repaired.parent_id, initial.candidate_id)
        self.assertEqual(safe_read(self.store.run, initial.artifact), b"admin && (u == o)")
        metadata = safe_read(self.store.run, repaired.artifact.replace("Implementation.lean", "candidate.json"))
        self.assertEqual(Candidate.model_validate(parse_json(metadata)), repaired)
        self.assertIn(b"-admin &&", safe_read(self.store.run, repaired.artifact.replace("Implementation.lean", "patch.diff")))
        with self.assertRaises(DuplicateCandidate):
            self.candidate("admin || (u == o)", initial.candidate_id, iteration=2)
        different_template = self.candidate("admin || (u == o)", template_digest=digest(b"template-v2"))
        self.assertNotEqual(different_template.candidate_id, repaired.candidate_id)
        different_toolchain = self.candidate("admin || (u == o)", toolchain_digest=digest(b"toolchain-v2"))
        self.assertNotEqual(different_toolchain.candidate_id, repaired.candidate_id)

    def test_source_tampering_is_detected_before_adding_candidate(self):
        path = self.store.run / "inputs/source/source.py"
        path.chmod(0o600)
        path.write_bytes(b"raise RuntimeError('changed')")
        with self.assertRaisesRegex(ValueError, "source changed"):
            self.candidate()
        self.assertFalse((self.store.run / "candidates").exists())

    def test_unknown_or_tampered_parent_is_rejected(self):
        with self.assertRaises(FileNotFoundError):
            self.candidate("false", digest(b"missing-parent"))
        initial = self.candidate()
        path = self.store.run / initial.artifact
        path.chmod(0o600)
        path.write_text("false")
        with self.assertRaisesRegex(ValueError, "parent implementation changed"):
            self.candidate("u == o", initial.candidate_id)

    def test_traversal_symlinks_and_special_files_are_rejected(self):
        outside = self.root / "outside"
        outside.write_bytes(b"host-secret-placeholder")
        (self.store.run / "link").symlink_to(self.root, target_is_directory=True)
        for name in ("../outside", "/etc/passwd", "link/outside"):
            with self.subTest(name=name), self.assertRaises((ValueError, OSError)):
                safe_read(self.store.run, name)
        (self.store.run / "secret").symlink_to(outside)
        with self.assertRaises(OSError):
            safe_read(self.store.run, "secret")
        os.mkfifo(self.store.run / "fifo")
        with self.assertRaises(ValueError):
            safe_read(self.store.run, "fifo")
        with self.assertRaises(ValueError):
            ArtifactStore(self.store.run / "link" / "malicious")
        self.assertFalse((self.root / "malicious").exists())

    def test_symlink_cannot_redirect_write_once(self):
        outside = self.root / "original"
        outside.write_bytes(b"untouched")
        (self.store.run / "redirect").symlink_to(outside)
        with self.assertRaises(FileExistsError):
            write_once(self.store.run, "redirect", b"replacement")
        self.assertEqual(outside.read_bytes(), b"untouched")
        (self.store.run / "dirlink").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            write_once(self.store.run, "dirlink/escaped", b"replacement")
        self.assertFalse((self.root / "escaped").exists())

    def test_audit_chain_records_hashes_and_detects_tampering(self):
        append_event(self.store.run, "TASK_INGESTED", task_digest=self.loaded.task_digest)
        append_event(self.store.run, "CANDIDATE_SAVED", task_digest=self.loaded.task_digest, evidence_digest=digest(b"evidence"))
        raw = safe_read(self.store.run, "events.jsonl")
        events = verify_events(raw)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[1].previous, digest(canonical_bytes(events[0])))
        data = raw.replace(b"TASK_INGESTED", b"TASK_MODIFIED")
        with self.assertRaisesRegex(ValueError, "chain"):
            verify_events(data)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            verify_events(raw.rstrip(b"\n"))
        with self.assertRaises(ValueError):
            append_event(self.store.run, "../secret", task_digest=self.loaded.task_digest)
        self.assertEqual(safe_read(self.store.run, "events.jsonl"), raw)


class TaskBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        base = load_task(ROOT / "benchmarks/pure/access/task.yaml")
        self.manifest = base.task.model_dump(mode="json")
        self.fixture = base.fixture_bytes
        self.source = base.source[0][1]
        self.path = self.root / "task.yaml"

    def write(self):
        self.path.write_text(yaml.safe_dump(self.manifest))
        (self.root / "source.py").write_bytes(self.source)
        (self.root / "fixtures.jsonl").write_bytes(self.fixture)

    def test_duplicate_ids_wrong_types_oversized_inputs_and_untrusted_expected_are_rejected(self):
        original = self.fixture
        invalid = [original + original.splitlines(keepends=True)[0],
                   original.replace(b'"type":"Int","value":"1"', b'"type":"Bool","value":true', 1),
                   original.replace(b'"args":', b'"expected":true,"args":', 1),
                   b"\n" + original]
        for data in invalid:
            self.fixture = data
            self.write()
            with self.subTest(data=data[:100]), self.assertRaises(ValueError):
                load_task(self.path)
        self.fixture = original
        self.manifest["validation"]["max_input_bytes"] = 10
        self.write()
        with self.assertRaises(ValueError):
            load_task(self.path)

    def test_changing_source_contract_or_fixture_changes_corresponding_digest(self):
        self.write()
        base = load_task(self.path)
        self.source += b"\n# edited\n"
        self.write()
        self.assertNotEqual(load_task(self.path).source_digest, base.source_digest)
        self.manifest["validation"]["mandatory_branch_coverage"] = 0.5
        self.write()
        self.assertNotEqual(load_task(self.path).task_digest, base.task_digest)
        self.fixture = self.fixture.replace(b"case-001", b"case-005")
        self.write()
        self.assertNotEqual(load_task(self.path).fixture_digest, base.fixture_digest)

    def test_ingestion_never_imports_source(self):
        self.source = b"raise RuntimeError('must never execute during ingestion')\n"
        self.write()
        self.assertEqual(load_task(self.path).source[0][1], self.source)

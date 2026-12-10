from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

from srcfa.cli import main
from srcfa.config import ROOT
from srcfa.serialization import parse_json, safe_read
from srcfa.storage.audit import verify_events


class CLITests(unittest.TestCase):
    def call(self, args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(args)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_static_validation_reports_reference_not_run(self):
        code, out, err = self.call(["validate-task", "--task", str(ROOT / "benchmarks/pure/access/task.yaml")])
        self.assertEqual((code, err), (0, ""))
        report = json.loads(out)
        self.assertEqual(report["status"], "VALIDATED_STATIC")
        self.assertEqual(report["reference_stability"], "NOT_RUN")
        self.assertEqual(report["assurance"], "NONE")

    def test_both_module_entrypoints_are_integrated(self):
        for module in (["srcfa"], ["harness", "srcfa"]):
            proc = subprocess.run([sys.executable, "-m", *module, "validate-task", "--task",
                                   "benchmarks/pure/access/task.yaml"], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["fixture_count"], 4)

    def test_ingest_persists_reproducible_manifest_and_host_audit(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "config.yaml"
            config.write_text(yaml.safe_dump({"schema_version": 1, "output_dir": str(Path(temp) / "runs")}))
            code, out, err = self.call(["ingest", "--task", str(ROOT / "benchmarks/pure/access/task.yaml"), "--config", str(config)])
            self.assertEqual((code, err), (0, ""))
            report = json.loads(out)
            self.assertEqual(report["status"], "INGESTED")
            run = Path(report["directory"])
            manifest = parse_json(safe_read(run, "manifest.json"))
            self.assertEqual(manifest["source_digest"], report["source_digest"])
            self.assertIsNone(manifest["config"]["endpoint_config"])
            self.assertEqual(manifest["assurance"], "NONE")
            self.assertEqual(len(verify_events(safe_read(run, "events.jsonl"))), 1)

    def test_run_without_a_configured_model_is_explicitly_unsupported(self):
        code, out, err = self.call(["run", "--task", str(ROOT / "benchmarks/pure/access/task.yaml")])
        self.assertEqual((code, err), (4, ""))
        self.assertEqual(json.loads(out)["status"], "UNSUPPORTED")
        self.assertEqual(json.loads(out)["model"], "NOT_CONFIGURED")

    def test_invalid_schema_diagnostics_do_not_echo_input_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "bad.yaml"
            config.write_text('schema_version: 1\napi_key: "FAKE_TEST_SECRET"\n')
            code, out, err = self.call(["doctor", "--config", str(config)])
            self.assertEqual(code, 2)
            self.assertEqual(json.loads(err)["status"], "INVALID")
            self.assertNotIn("FAKE_TEST_SECRET", out + err)

    def test_missing_files_report_infrastructure_error(self):
        with tempfile.TemporaryDirectory() as temp:
            code, _, err = self.call(["validate-task", "--task", str(Path(temp) / "missing.yaml")])
            self.assertEqual(code, 3)
            self.assertEqual(json.loads(err)["status"], "INFRA_ERROR")

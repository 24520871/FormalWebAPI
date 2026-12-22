"""Offline tests of public task boundaries and trajectory preparation."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness.interfaces import Budget, Endpoint, Settings
from harness.tasks import ROOT, inside

TASKS = ROOT / "benchmarks/vampi/benchmark_tasks"


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(Endpoint("test-model", "http://127.0.0.1:8000/v1"),
                                 output_dir=self.temp.name)

    def task(self, prefix):
        return next(TASKS.glob(f"{prefix}*/*_001.json"))

    def test_invalid_budgets_and_credential_urls_are_rejected(self):
        for kwargs in ({"wall_seconds": float("nan")}, {"wall_seconds": 0},
                       {"max_output_tokens": 0}, {"max_output_tokens": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Budget(**kwargs)
        for url in ("file:///tmp/model", "http://user:secret@localhost/v1", "http://localhost/v1?key=secret"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                Endpoint("test", url)

    def test_input_path_cannot_escape_benchmark(self):
        with self.assertRaises(ValueError):
            inside(Path(self.temp.name), "../private-proof.lean")

    def test_cli_rejects_skills_in_no_skill_condition(self):
        result = subprocess.run([sys.executable, "-m", "harness", "run", "--task", str(self.task("T3")),
                                 "--skill", "/tmp/unused-skill.md", "--dry-run"], cwd=ROOT, capture_output=True)
        self.assertEqual(result.returncode, 2)

if __name__ == "__main__":
    unittest.main()

"""Offline tests of public task boundaries and trajectory preparation."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from harness.interfaces import Budget, Endpoint, Settings, Skill
from harness.runner import DeepSeekRunner, prepare
from harness.skills import NoSkills, SkillNetSkills, StaticSkills
from harness.tasks import ROOT, inside

TASKS = ROOT / "benchmarks/vampi/benchmark_tasks"


class InterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(Endpoint("test-model", "http://127.0.0.1:8000/v1"),
                                 output_dir=self.temp.name)

    def task(self, prefix):
        return next(TASKS.glob(f"{prefix}*/*.json"))

    def test_all_seed_tasks_export_without_solutions(self):
        for task in TASKS.glob("*/*.json"):
            with self.subTest(task=task.name):
                run = prepare(task, self.settings, NoSkills())
                prompt = (run.directory / "prompt.md").read_text()
                self.assertNotIn('"ground_truth"', prompt)
                self.assertFalse(list(run.workspace.rglob("Proofs.lean")))
                self.assertFalse(list(run.workspace.rglob("Fixtures.lean")))
                self.assertFalse((run.workspace / ".lake").exists())
                self.assertEqual(json.loads((run.directory / "summary.json").read_text())["solved"], None)

    def test_t4_import_closure_excludes_patched_model(self):
        run = prepare(self.task("T4"), self.settings, NoSkills())
        self.assertTrue((run.workspace / "formal_ground_truth/VampiFormal/Common/Basic.lean").exists())
        self.assertFalse(list(run.workspace.rglob("V2_Patched")))

    def test_independent_trajectories_have_fresh_ids_and_workspaces(self):
        a = prepare(self.task("T3"), self.settings, NoSkills())
        b = prepare(self.task("T3"), self.settings, NoSkills())
        self.assertNotEqual(a.session_id, b.session_id)
        self.assertNotEqual(a.workspace, b.workspace)
        self.assertEqual(a.manifest["prompt_sha256"], b.manifest["prompt_sha256"])

    def test_static_skill_is_snapshotted(self):
        path = Path(self.temp.name) / "SKILL.md"
        path.write_text("Use cases on an authentication result.")
        run = prepare(self.task("T3"), self.settings, StaticSkills([path]))
        sha = run.manifest["skills"][0]["sha256"]
        path.write_text("changed later")
        self.assertEqual(run.manifest["skills"][0]["sha256"], sha)
        self.assertIn("Use cases", (run.directory / "skills/000.md").read_text())

    def test_skillnet_router_only_receives_public_task(self):
        def route(task):
            self.assertNotIn("ground_truth", task)
            return [Skill("chosen", "Use a case split.", "approved-corpus/skill-a")]
        run = prepare(self.task("T3"), self.settings, SkillNetSkills(route))
        self.assertEqual(run.manifest["skill_mode"], "skillnet")
        self.assertEqual(run.manifest["skills"][0]["name"], "chosen")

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

    def test_missing_credential_is_recorded_without_starting_worker(self):
        run = prepare(self.task("T3"), self.settings, NoSkills())
        with patch.dict(os.environ, {}, clear=True), patch("harness.runner.subprocess.Popen") as popen:
            result = DeepSeekRunner().run(run, self.settings)
        popen.assert_not_called()
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["solved"])

    def test_cli_rejects_skills_in_no_skill_condition(self):
        result = subprocess.run([sys.executable, "-m", "harness", "run", "--task", str(self.task("T3")),
                                 "--skill", "/tmp/unused-skill.md", "--dry-run"], cwd=ROOT, capture_output=True)
        self.assertEqual(result.returncode, 2)

    def test_worker_timeout_is_recorded_and_process_is_reaped(self):
        run = prepare(self.task("T3"), self.settings, NoSkills())
        with patch.dict(os.environ, {"WEBAPI_MODEL_API_KEY": "fake-secret"}), \
             patch("harness.runner.distribution_version", return_value="0.2.2rc2"), \
             patch("harness.runner.subprocess.Popen") as popen, \
             patch("harness.runner.kill_process_group") as kill:
            popen.return_value.wait.side_effect = [subprocess.TimeoutExpired("worker", 1), None]
            result = DeepSeekRunner().run(run, self.settings)
        kill.assert_called_once_with(popen.return_value)
        self.assertEqual(result["status"], "timed_out")
        self.assertIsNone(result["solved"])

    def test_execution_cannot_change_prepared_model_or_budget(self):
        run = prepare(self.task("T3"), self.settings, NoSkills())
        changed = Settings(Endpoint("another-model", "http://127.0.0.1:8000/v1"),
                           output_dir=self.temp.name)
        with self.assertRaisesRegex(ValueError, "must match"):
            DeepSeekRunner().run(run, changed)

    def test_worker_inherits_connection_timeout_and_existing_node_options(self):
        for timeout in (None, 2000):
            for existing in ("", "--max-old-space-size=768"):
                with self.subTest(timeout=timeout, existing=existing):
                    endpoint = replace(self.settings.endpoint, connect_attempt_timeout_ms=timeout)
                    settings = replace(self.settings, endpoint=endpoint)
                    run = prepare(self.task("T3"), settings, NoSkills())
                    with patch.dict(os.environ, {"WEBAPI_MODEL_API_KEY": "fake-secret", "NODE_OPTIONS": existing}), \
                         patch("harness.runner.distribution_version", return_value="0.2.2rc2"), \
                         patch("harness.runner.subprocess.Popen") as popen:
                        popen.return_value.returncode = 1
                        DeepSeekRunner().run(run, settings)
                        self.assertEqual(os.environ["NODE_OPTIONS"], existing)
                    child_env = popen.call_args.kwargs["env"]
                    expected = existing
                    if timeout is not None:
                        expected = (existing + " --network-family-autoselection-attempt-timeout=2000").strip()
                    self.assertEqual(child_env["NODE_OPTIONS"], expected)
                    self.assertEqual(child_env["WEBAPI_MODEL_API_KEY"], "fake-secret")


if __name__ == "__main__":
    unittest.main()

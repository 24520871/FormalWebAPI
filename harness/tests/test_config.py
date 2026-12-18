"""Credential loading and artifact boundaries for local YAML configuration."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from harness.config import load_settings
from harness.interfaces import settings_dict
from harness.runner import prepare
from harness.skills import NoSkills
from harness.tasks import ROOT


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "config.yaml"
        self.data = {
            "endpoint": {"model": "test-model", "base_url": "http://localhost:8000/v1"},
            "output_dir": str(Path(self.temp.name) / "runs"),
        }

    def load(self):
        self.path.write_text(yaml.safe_dump(self.data), encoding="utf-8")
        return load_settings(self.path)

    def test_yaml_key_is_inherited_but_excluded_from_artifacts(self):
        key = "fake-config-secret"
        self.data["endpoint"].update(api_key=key, api_key_env="TEST_MODEL_KEY")
        with patch.dict(os.environ, {"TEST_MODEL_KEY": "old-value"}):
            settings = self.load()
            self.assertEqual(os.environ["TEST_MODEL_KEY"], key)
            self.assertNotIn(key, repr(settings))
            self.assertNotIn(key, json.dumps(settings_dict(settings)))
            task = ROOT / "benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json"
            run = prepare(task, settings, NoSkills())
            for path in run.directory.rglob("*"):
                if path.is_file():
                    self.assertNotIn(key, path.read_text(), str(path))

    def test_environment_only_config_preserves_existing_key(self):
        with patch.dict(os.environ, {"WEBAPI_MODEL_API_KEY": "existing-key"}):
            self.load()
            self.assertEqual(os.environ["WEBAPI_MODEL_API_KEY"], "existing-key")

    def test_yaml_key_uses_default_environment_name(self):
        self.data["endpoint"]["api_key"] = "fake-secret"
        with patch.dict(os.environ, {}, clear=True):
            self.load()
            self.assertEqual(os.environ["WEBAPI_MODEL_API_KEY"], "fake-secret")

    def test_invalid_key_is_rejected_without_mutating_environment(self):
        for value in (None, "", "  ", 123, ["secret"], "secret\x00"):
            with self.subTest(value=value), patch.dict(os.environ, {}, clear=True):
                self.data["endpoint"]["api_key"] = value
                with self.assertRaisesRegex(ValueError, "endpoint.api_key"):
                    self.load()
                self.assertNotIn("WEBAPI_MODEL_API_KEY", os.environ)

    def test_reasoning_effort_is_loaded_and_invalid_values_are_rejected(self):
        self.data["endpoint"]["reasoning_effort"] = "medium"
        self.assertEqual(self.load().endpoint.reasoning_effort, "medium")
        self.data["endpoint"]["reasoning_effort"] = "off"
        self.assertEqual(self.load().endpoint.reasoning_effort, "off")
        for value in ("", "unknown", 123, False):
            with self.subTest(value=value):
                self.data["endpoint"]["reasoning_effort"] = value
                with self.assertRaisesRegex(ValueError, "reasoning_effort"):
                    self.load()

    def test_qwen4_template_loads_without_embedding_a_key(self):
        template = ROOT / "harness/config.qwen4.example.yaml"
        with patch.dict(os.environ, {}, clear=True):
            settings = load_settings(template)
            self.assertEqual(settings.endpoint.api_key_env, "QWEN4_API_KEY")
            self.assertEqual(settings.endpoint.reasoning_effort, None)
            self.assertEqual(settings.budget.max_output_tokens, 8192)
            self.assertNotIn("QWEN4_API_KEY", os.environ)
        self.assertNotIn("api_key:", template.read_text())

    def test_invalid_config_does_not_load_key(self):
        self.data["endpoint"].update(api_key="fake-secret", api_key_env="not-an-env-name")
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                self.load()
            self.assertNotIn("not-an-env-name", os.environ)

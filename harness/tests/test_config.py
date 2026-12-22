"""Credential loading and artifact boundaries for local YAML configuration."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from harness.config import load_settings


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
        for value in ("", "unknown", 123, False):
            with self.subTest(value=value):
                self.data["endpoint"]["reasoning_effort"] = value
                with self.assertRaisesRegex(ValueError, "reasoning_effort"):
                    self.load()

    def test_invalid_config_does_not_load_key(self):
        self.data["endpoint"].update(api_key="fake-secret", api_key_env="not-an-env-name")
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                self.load()
            self.assertNotIn("not-an-env-name", os.environ)

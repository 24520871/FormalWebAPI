"""Unit tests with a mocked HTTP boundary; no fake backend is used in real runs."""
import io
import json
import os
from email.message import Message as Headers
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from harness.interfaces import Endpoint

from srcfa.agents.provider import Message, NoRedirect, OpenRouterProvider, ProviderError
from srcfa.config import Config, ModelOptions, ROOT, load_config
from srcfa.model_smoke import model_smoke


class HTTPResponse(io.BytesIO):
    def __init__(self, data):
        super().__init__(json.dumps(data).encode())
        self.status = 200
        self.headers = Headers()
        self.headers["Content-Type"] = "application/json"


class ProviderUnitTests(unittest.TestCase):
    def setUp(self):
        self.endpoint = Endpoint("nvidia/nemotron-3-ultra-550b-a55b:free", "https://openrouter.ai/api/v1", api_key_env="UNIT_PROVIDER_KEY")
        self.provider = OpenRouterProvider(self.endpoint, ModelOptions())
        self.data = {"id": "unit-request", "model": self.endpoint.model.removesuffix(":free"), "provider": "unit-provider",
                     "choices": [{"message": {"content": "READY", "reasoning": "unit-private-reasoning"}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 9, "completion_tokens": 20, "completion_tokens_details": {"reasoning_tokens": 15}}}
        self.messages = (Message(role="user", content="Reply READY"),)

    def complete(self):
        return self.provider.complete(self.messages, max_output_tokens=128, timeout_s=10.0)

    def test_request_preserves_model_and_reasoning_without_fallback_or_secret_artifacts(self):
        with patch.dict(os.environ, {"UNIT_PROVIDER_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as build:
            build.return_value.open.return_value = HTTPResponse(self.data)
            result = self.complete()
        request = build.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/chat/completions")
        payload = json.loads(request.data)
        self.assertEqual(payload["model"], self.endpoint.model)
        self.assertEqual(payload["reasoning"], {"enabled": True})
        self.assertEqual(payload["provider"], {"allow_fallbacks": False, "require_parameters": True})
        self.assertEqual(payload["max_tokens"], 128)
        self.assertEqual(result.usage.reasoning_tokens, 15)
        self.assertNotIn("unit-private-reasoning", result.model_dump_json())
        self.assertNotIn("unit-secret", result.model_dump_json())
        self.assertEqual(result.reported_model, self.data["model"])

    def test_protocol_failures_cannot_return_a_completion(self):
        cases = [({"model": "different/model"}, "MODEL_MISMATCH"),
                 ({"choices": []}, "INVALID_CHOICES"),
                 ({"error": {"message": "unavailable"}}, "PROVIDER_ERROR"),
                 ({"choices": [{"message": {"content": None}, "finish_reason": "length"}]}, "INCOMPLETE_COMPLETION"),
                 ({"choices": [{"message": {"content": "unit-secret"}, "finish_reason": "stop"}]}, "CREDENTIAL_ECHO_REJECTED"),
                 ({"usage": {"prompt_tokens": True, "completion_tokens": 1}}, "PROTOCOL_ERROR"),
                 ({"usage": {"prompt_tokens": 1, "completion_tokens": 129}}, "OUTPUT_BUDGET_VIOLATION")]
        for changes, expected in cases:
            with self.subTest(expected=expected), patch.dict(os.environ, {"UNIT_PROVIDER_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as build:
                build.return_value.open.return_value = HTTPResponse({**self.data, **changes})
                with self.assertRaises(ProviderError) as raised:
                    self.complete()
                self.assertEqual(raised.exception.code, expected)
                self.assertEqual(build.return_value.open.call_count, 1)

    def test_http_failures_are_sanitized_and_never_retried(self):
        error = HTTPError("https://openrouter.ai", 429, "unit-secret", {}, io.BytesIO(b"unit-secret"))
        with patch.dict(os.environ, {"UNIT_PROVIDER_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as build:
            build.return_value.open.side_effect = error
            with self.assertRaises(ProviderError) as raised:
                self.complete()
            self.assertEqual(raised.exception.http_status, 429)
            self.assertNotIn("unit-secret", str(raised.exception))
            self.assertEqual(build.return_value.open.call_count, 1)
        with self.assertRaises(ProviderError):
            NoRedirect().redirect_request(None, None, 302, "redirect", {}, "https://unauthorized.test")

    def test_missing_key_is_explicit_and_does_not_open_network(self):
        with patch.dict(os.environ, {}, clear=True), patch("srcfa.agents.provider.build_opener") as build:
            with self.assertRaises(ProviderError) as raised:
                self.complete()
            self.assertEqual(raised.exception.code, "MISSING_CREDENTIAL")
            build.assert_not_called()

    def test_unpinned_alias_is_explicit_and_smoke_is_not_verification(self):
        config = load_config(ROOT / "configs/srcfa/openrouter.yaml")
        self.assertTrue(config.allow_unpinned_model)
        self.assertIsNone(config.model_revision)
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"OPENROUTER_API_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as build:
            config = Config.model_validate({**config.model_dump(mode="json"), "output_dir": temp})
            build.return_value.open.return_value = HTTPResponse(self.data)
            report = model_smoke(config)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["assurance"], "NONE")
            self.assertEqual(report["revision_status"], "UNPINNED_PROVIDER_ALIAS")
            self.assertEqual(report["budget"]["model_calls"], 1)
            saved = (Path(report["directory"]) / "model-smoke.json").read_text()
            self.assertNotIn("unit-secret", saved)
            self.assertNotIn("unit-private-reasoning", saved)

    def test_config_cannot_add_unauthorized_provider_destinations(self):
        with self.assertRaises(ValueError):
            OpenRouterProvider(Endpoint("model", "https://unauthorized.test"), ModelOptions())

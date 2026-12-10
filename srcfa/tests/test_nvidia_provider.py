"""NVIDIA protocol tests use a mocked HTTP stream, never real credentials."""
import io
import json
import os
from email.message import Message as Headers
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from harness.config import load_settings
from harness.interfaces import Endpoint
from srcfa.agents.provider import Message, NvidiaProvider, ProviderError, build_provider
from srcfa.config import Config, NvidiaOptions, ROOT, load_config
from srcfa.model_smoke import model_smoke


class StreamResponse(io.BytesIO):
    def __init__(self, raw):
        super().__init__(raw)
        self.status = 200
        self.headers = Headers()
        self.headers["Content-Type"] = "text/event-stream"


class NvidiaProviderTests(unittest.TestCase):
    def setUp(self):
        self.endpoint = Endpoint("mistralai/mistral-large-4-1t-a52b", "https://integrate.api.nvidia.com/v1",
                                 api_key_env="UNIT_NVIDIA_KEY")
        self.provider = build_provider(self.endpoint, NvidiaOptions())
        self.messages = (Message(role="user", content="Reply READY"),)
        self.chunks = [
            {"id": "nvidia-unit", "model": self.endpoint.model, "choices": [
                {"index": 0, "delta": {"reasoning_content": "private thought"}, "finish_reason": None}]},
            {"choices": [{"index": 0, "delta": {"content": "REA"}}]},
            {"choices": [{"index": 0, "delta": {"content": "DY"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 30,
                                       "completion_tokens_details": {"reasoning_tokens": 27}}},
        ]

    def raw(self, chunks=None, *, done=True):
        return (": keepalive\n\n" + "".join("data: " + json.dumps(c) + "\n\n" for c in
                (chunks if chunks is not None else self.chunks)) + ("data: [DONE]\n\n" if done else "")).encode()

    def complete(self, raw=None):
        with patch.dict(os.environ, {"UNIT_NVIDIA_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as build:
            build.return_value.open.return_value = StreamResponse(self.raw() if raw is None else raw)
            result = self.provider.complete(self.messages, max_output_tokens=8192, timeout_s=10)
            return result, build.return_value.open.call_args.args[0]

    def test_exact_payload_sse_content_usage_and_private_reasoning(self):
        result, request = self.complete()
        self.assertEqual(request.full_url, self.endpoint.base_url + "/chat/completions")
        self.assertEqual(request.get_header("Accept"), "text/event-stream")
        self.assertEqual(json.loads(request.data), {
            "model": self.endpoint.model, "messages": [{"role": "user", "content": "Reply READY"}],
            "max_tokens": 8192, "stream": True, "stream_options": {"include_usage": True}, "temperature": 0.5, "top_p": 1.0,
            "frequency_penalty": 0.0, "presence_penalty": 0.0, "reasoning_effort": "high"})
        self.assertEqual(result.content, "READY")
        self.assertEqual(result.usage.output_tokens, 30)
        self.assertEqual(result.usage.reasoning_tokens, 27)
        self.assertNotIn("private thought", result.model_dump_json())
        self.assertNotIn("unit-secret", result.model_dump_json())

    def test_truncation_wrong_model_and_error_chunks_never_succeed(self):
        for raw, expected in [
            (self.raw(done=False), "INCOMPLETE_COMPLETION"),
            (self.raw([{"model": "other", "choices": []}]), "MODEL_MISMATCH"),
            (self.raw([{"choices": [{"index": 1}]}]), "INVALID_CHOICES"),
            (self.raw([{"error": "service unavailable"}]), "PROVIDER_ERROR"),
            (self.raw()[:-2], "PROTOCOL_ERROR"),
            (self.raw(self.chunks[:2]), "INCOMPLETE_COMPLETION"),
            (b"data: " + b"x" * 1_048_577, "RESPONSE_TOO_LARGE"),
        ]:
            with self.subTest(expected=expected), self.assertRaises(ProviderError) as caught:
                self.complete(raw)
            self.assertEqual(caught.exception.code, expected)
            self.assertNotIn("unit-secret", str(caught.exception))

    def test_credential_echo_in_discarded_or_escaped_metadata_is_rejected(self):
        for chunk in [{"unused": "unit-secret"}, {"choices": [{"delta": {"reasoning": "unit-secret"}}]}]:
            raw = self.raw([chunk]).replace(b"unit-secret", b"unit-\\u0073ecret")
            with self.assertRaises(ProviderError) as caught:
                self.complete(raw)
            self.assertEqual(caught.exception.code, "CREDENTIAL_ECHO_REJECTED")

    def test_sse_multiline_events_preserve_unicode_content(self):
        raw = self.raw().replace(b'{"choices":', b'{\ndata: "choices":')
        self.assertEqual(self.complete(raw)[0].content, "READY")

    def test_missing_usage_stays_unknown_in_smoke_artifact(self):
        config = load_config(ROOT / "configs/srcfa/nvidia.yaml")
        settings = load_settings(config.repository_path(config.endpoint_config))
        self.assertEqual(settings.budget.max_output_tokens, 8192)
        self.assertIsInstance(config.model_options, NvidiaOptions)
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"NVIDIA_API_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as build:
            config = Config.model_validate({**config.model_dump(), "output_dir": temp})
            build.return_value.open.return_value = StreamResponse(self.raw(self.chunks[:-1]))
            report = model_smoke(config)
            self.assertEqual(report["status"], "USAGE_UNKNOWN")
            self.assertIsNone(report["completion"]["usage"])
            self.assertEqual(report["budget"]["model_calls"], 1)
            self.assertNotIn("private thought", (Path(report["directory"]) / "model-smoke.json").read_text())

    def test_missing_key_and_http_failure_never_retry_or_fallback(self):
        with patch.dict(os.environ, {}, clear=True), patch("srcfa.agents.provider.build_opener") as build:
            with self.assertRaises(ProviderError) as caught:
                self.provider.complete(self.messages, max_output_tokens=8192, timeout_s=10)
            self.assertEqual(caught.exception.code, "MISSING_CREDENTIAL")
            build.assert_not_called()
        error = HTTPError(self.endpoint.base_url, 401, "unit-secret", {}, io.BytesIO(b"unit-secret"))
        with patch.dict(os.environ, {"UNIT_NVIDIA_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as build:
            build.return_value.open.side_effect = error
            with self.assertRaises(ProviderError) as caught:
                self.provider.complete(self.messages, max_output_tokens=8192, timeout_s=10)
            self.assertEqual(caught.exception.http_status, 401)
            self.assertEqual(build.return_value.open.call_count, 1)
            self.assertNotIn("unit-secret", str(caught.exception))

    def test_provider_destination_and_options_are_explicit(self):
        with self.assertRaises(ValueError):
            NvidiaProvider(Endpoint("model", "https://unauthorized.test"), NvidiaOptions())
        with self.assertRaises(ValueError):
            Config.model_validate({"schema_version": 1, "model_options": {"provider": "nvidia", "reasoning_enabled": True}})
        self.assertIsInstance(self.provider, NvidiaProvider)

"""Exercise configured chat endpoints with mocked HTTP; no model calls."""
import io
import json
import os
from email.message import Message as Headers
import unittest
from unittest.mock import patch

from harness.interfaces import Budget, Endpoint, Settings
from srcfa.agents.provider import Message, OpenAICompatibleProvider, ProviderError, build_provider
from srcfa.config import OpenAICompatibleOptions, ROOT, load_config
from srcfa.vampi.runner import input_reservation


class StreamResponse(io.BytesIO):
    status = 200

    def __init__(self, chunks):
        super().__init__(("".join("data: " + json.dumps(c) + "\n\n" for c in chunks)
                          + "data: [DONE]\n\n").encode())
        self.headers = Headers()
        self.headers["Content-Type"] = "text/event-stream"


class OpenAICompatibleProviderTests(unittest.TestCase):
    def setUp(self):
        self.endpoint = Endpoint("unit-model", "https://configured.example/v1",
                                 api_key_env="UNIT_COMPATIBLE_KEY", reasoning_effort="high")
        self.provider = build_provider(self.endpoint, OpenAICompatibleOptions())
        self.messages = (Message(role="user", content="Reply READY"),)

    def test_configured_endpoint_stream_and_usage(self):
        chunks = [{"id": "unit-request", "model": "unit-model", "choices": [
            {"index": 0, "delta": {"content": "READY"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 4}}]
        with patch.dict(os.environ, {"UNIT_COMPATIBLE_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as opener:
            opener.return_value.open.return_value = StreamResponse(chunks)
            result = self.provider.complete(self.messages, max_output_tokens=128, timeout_s=10)
        request = opener.return_value.open.call_args.args[0]
        self.assertIsInstance(self.provider, OpenAICompatibleProvider)
        self.assertEqual(request.full_url, "https://configured.example/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer unit-secret")
        payload = json.loads(request.data)
        self.assertEqual(payload["reasoning_effort"], "high")
        self.assertNotIn("provider", payload)
        self.assertNotIn("reasoning", payload)
        self.assertNotIn("max_response_bytes", payload)
        self.assertEqual(result.content, "READY")
        self.assertEqual(result.usage.input_tokens, 12)
        self.assertEqual(result.usage.output_tokens, 4)
        self.assertNotIn("unit-secret", result.model_dump_json())

    def test_mismatched_model_is_rejected(self):
        with patch.dict(os.environ, {"UNIT_COMPATIBLE_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as opener:
            opener.return_value.open.return_value = StreamResponse([{"model": "other", "choices": []}])
            with self.assertRaises(ProviderError) as caught:
                self.provider.complete(self.messages, max_output_tokens=128, timeout_s=10)
        self.assertEqual(caught.exception.code, "MODEL_MISMATCH")

    def test_nemotron_thinking_parameters_match_chat_completions(self):
        endpoint = Endpoint("nvidia/nemotron-3-ultra-550b-a55b", "https://integrate.api.nvidia.com/v1")
        provider = build_provider(endpoint, OpenAICompatibleOptions(
            temperature=1.0, top_p=0.95, enable_thinking=True,
            medium_effort=False, force_nonempty_content=True))
        payload = provider.payload(self.messages, 32768)
        self.assertEqual(payload["model"], endpoint.model)
        self.assertEqual(payload["temperature"], 1.0)
        self.assertEqual(payload["top_p"], 0.95)
        self.assertEqual(payload["max_tokens"], 32768)
        self.assertEqual(payload["chat_template_kwargs"], {
            "enable_thinking": True, "medium_effort": False, "force_nonempty_content": True})
        self.assertNotIn("reasoning_effort", payload)
        self.assertNotIn("extra_body", payload)

    def test_metadata_heavy_stream_can_exceed_one_mib_before_code_arrives(self):
        reasoning = {"model": "unit-model", "padding": "x" * 1024,
                     "choices": [{"index": 0, "delta": {"reasoning_content": "r"}, "finish_reason": None}]}
        chunks = [reasoning] * 1100 + [
            {"id": "large-stream", "model": "unit-model", "choices": [
                {"index": 0, "delta": {"content": "READY"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 1200}},
        ]
        stream = StreamResponse(chunks)
        self.assertGreater(len(stream.getvalue()), 1_048_576)
        with patch.dict(os.environ, {"UNIT_COMPATIBLE_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as opener:
            opener.return_value.open.return_value = stream
            result = self.provider.complete(self.messages, max_output_tokens=16384, timeout_s=10)
        self.assertEqual(result.content, "READY")
        self.assertEqual(result.usage.output_tokens, 1200)
        self.assertNotIn("reasoning_content", result.model_dump_json())

    def test_configured_stream_byte_limit_is_still_enforced(self):
        provider = build_provider(self.endpoint, OpenAICompatibleOptions(max_response_bytes=4096))
        chunks = [{"model": "unit-model", "padding": "x" * 5000, "choices": []}]
        with patch.dict(os.environ, {"UNIT_COMPATIBLE_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as opener:
            opener.return_value.open.return_value = StreamResponse(chunks)
            with self.assertRaises(ProviderError) as caught:
                provider.complete(self.messages, max_output_tokens=128, timeout_s=10)
        self.assertEqual(caught.exception.code, "RESPONSE_TOO_LARGE")

    def test_explicit_response_alias_is_accepted_without_changing_request_model(self):
        provider = build_provider(self.endpoint, OpenAICompatibleOptions(response_model="canonical-model"))
        chunks = [{"id": "unit-alias", "model": "canonical-model", "choices": [
            {"index": 0, "delta": {"content": "READY"}, "finish_reason": "stop"}]}]
        with patch.dict(os.environ, {"UNIT_COMPATIBLE_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as opener:
            opener.return_value.open.return_value = StreamResponse(chunks)
            result = provider.complete(self.messages, max_output_tokens=128, timeout_s=10)
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(json.loads(request.data)["model"], "unit-model")
        self.assertEqual(result.requested_model, "unit-model")
        self.assertEqual(result.reported_model, "canonical-model")

    def test_response_alias_does_not_accept_an_unrelated_model(self):
        provider = build_provider(self.endpoint, OpenAICompatibleOptions(response_model="canonical-model"))
        with patch.dict(os.environ, {"UNIT_COMPATIBLE_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as opener:
            opener.return_value.open.return_value = StreamResponse([{"model": "unrelated", "choices": []}])
            with self.assertRaises(ProviderError) as caught:
                provider.complete(self.messages, max_output_tokens=128, timeout_s=10)
        self.assertEqual(caught.exception.code, "MODEL_MISMATCH")

    def test_vampi_preset_uses_harness_configuration(self):
        config = load_config(ROOT / "configs/srcfa/vampi-harness.yaml")
        self.assertEqual(config.dataset, "vampi")
        self.assertEqual(config.endpoint_config, "harness/config.yaml")
        self.assertIsInstance(config.model_options, OpenAICompatibleOptions)

    def test_context_reservation_leaves_output_space_without_counting_bytes_as_tokens(self):
        config = load_config(ROOT / "configs/srcfa/vampi-harness.yaml")
        settings = Settings(endpoint=Endpoint("unit-model", "https://configured.example/v1", context_window=32768),
                            budget=Budget(max_output_tokens=16384))
        request = (Message(role="user", content="source code " * 3000),)
        self.assertEqual(input_reservation(request, settings, config), 16384)

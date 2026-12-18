"""Streaming pilot uses the existing SSE transport without changing model prompts."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import convert


class FakeClient:
    def __init__(self, base_url, model, api_key, **kwargs):
        self.model = model
        self.max_tokens = kwargs["max_tokens"]
        self.last_completion = {}

    def complete(self, messages):
        self.last_completion = {"prompt_tokens": None, "completion_tokens": None,
                                "model_reported": self.model}
        return "```lean\ndef trial := 1\n```"


class StreamingPilotTests(unittest.TestCase):
    def test_pinned_model_and_missing_usage(self):
        cfg = {"gateway": {"base_url": "https://example.org/v1", "api_key_env": "PILOT_KEY"},
               "models": {"model1": "qwen"}, "generation": {"temperature": 0.2, "max_tokens": 128,
                                                         "stream": True}}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"PILOT_KEY": "test-only"}):
            with patch("harness.llm_client.ChatClient", FakeClient):
                llm = convert.LLM(cfg, Path(tmp) / "log.jsonl")
                llm.max_tokens = 8192
                usage = convert.Usage()
                self.assertIn("trial", llm.chat("qwen", [{"role": "user", "content": "x"}], usage, "unit"))
                self.assertEqual(llm.client.max_tokens, 8192)
                self.assertEqual((usage.prompt, usage.completion), (0, 0))
                self.assertEqual(usage.models, {"qwen"})
                with self.assertRaises(ValueError):
                    llm.chat("other-model", [], usage, "checker")
                self.assertNotIn("test-only", (Path(tmp) / "log.jsonl").read_text())


if __name__ == "__main__":
    unittest.main()

"""Fake OpenAI endpoint: ReAct does not need an external model or real key."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from harness.llm_client import ChatClient, EmptyContentError
from harness.tasks import ROOT


class ChatHTTPTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        received = self.requests

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.respond({"data": [{"id": "mock-one"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, body, self.headers.get("Authorization")))
                count = len(received)
                if body.get("model") == "fail-then-ok" and count == 1:
                    self.send_error(502)
                    return
                if body.get("model") == "auth-rejected":
                    self.send_error(401)
                    return
                if count == 1:
                    decision = {"thought": "Inspect", "action": "list_dir", "args": {"path": "."}}
                else:
                    decision = {"thought": "Observed", "action": "finish",
                                "args": {"answer": "Đã liệt kê file công khai."}}
                self.respond({"choices": [{"message": {"content": json.dumps(decision)}}]})

            def respond(self, data):
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(lambda: self.thread.join(timeout=2))
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"

    def test_model_discovery_and_payload(self):
        client = ChatClient(self.base, "", "fake-private-key")
        self.assertEqual(client.resolve_model(), "mock-one")
        self.assertIn("list_dir", client.complete([{"role": "user", "content": "Hello"}]))
        path, payload, auth = self.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(payload["model"], "mock-one")
        self.assertEqual(payload["max_tokens"], 8192)
        self.assertEqual(payload["temperature"], 0.1)
        self.assertEqual(auth, "Bearer fake-private-key")
        self.assertEqual(client.last_completion["finish_reason"], None)

    def test_react_reasoning_effort_is_forwarded_only_when_selected(self):
        client = ChatClient(self.base, "mock-one", "fake-private-key", reasoning_effort="none")
        client.complete([{"role": "user", "content": "Hello"}])
        self.assertEqual(self.requests[0][1]["reasoning_effort"], "none")
        ChatClient(self.base, "mock-one", "fake-private-key").complete(
            [{"role": "user", "content": "Hello"}])
        self.assertNotIn("reasoning_effort", self.requests[1][1])

    def test_http_502_is_transient_but_401_is_not(self):
        from harness.llm_client import TransientModelError
        messages = [{"role": "user", "content": "Hello"}]
        with self.assertRaises(TransientModelError):
            ChatClient(self.base, "fail-then-ok", "fake-private-key").complete(messages)
        self.assertIn("finish", ChatClient(self.base, "fail-then-ok", "fake-private-key")
                      .complete(messages))
        with self.assertRaises(RuntimeError) as error:
            ChatClient(self.base, "auth-rejected", "fake-private-key").complete(messages)
        self.assertNotIsInstance(error.exception, TransientModelError)

    def test_react_import_does_not_import_private_evaluator(self):
        result = subprocess.run(
            [sys.executable, "-c",
             "import sys, harness.react; assert 'harness.evaluate' not in sys.modules"],
            cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_empty_content_reports_token_usage_without_response_body(self):
        client = ChatClient(self.base, "mock-one", "fake-private-key")
        client._request = lambda *args: {"choices": [
            {"message": {"content": ""}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 32000, "completion_tokens": 99}}
        with self.assertRaises(EmptyContentError) as error:
            client.complete([{"role": "user", "content": "Hello"}])
        self.assertIn("prompt_tokens=32000", str(error.exception))
        self.assertIn("completion_tokens=99", str(error.exception))
        self.assertNotIn("fake-private-key", str(error.exception))

    def test_qwen_reasoning_metadata_is_counted_without_storing_thoughts(self):
        client = ChatClient(self.base, "qwen3.5-9b", "fake-private-key",
                            reasoning_effort="medium")
        client._request = lambda *args: {
            "model": "qwen3.5:9b-16k",
            "choices": [{"message": {"content": "2", "reasoning": "private thought"},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 164},
        }
        self.assertEqual(client.complete([{"role": "user", "content": "1+1"}]), "2")
        self.assertEqual(client.last_completion["reasoning_chars"], len("private thought"))
        self.assertEqual(client.last_completion["model_reported"], "qwen3.5:9b-16k")
        self.assertNotIn("private thought", str(client.last_completion))
        client._request = lambda *args: {
            "model": "qwen3.5:9b-16k",
            "choices": [{"message": {"content": "2"}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 16383, "completion_tokens": 1},
        }
        with self.assertRaisesRegex(RuntimeError, "truncated Qwen prompt"):
            client.complete([{"role": "user", "content": "long prompt"}])

    def test_cli_agent_stays_separate_from_sdk(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.yaml"
            config.write_text(f"endpoint:\n  base_url: {self.base}\n"
                              "  api_key_env: FAKE_TEST_KEY\nbudget:\n  wall_seconds: 30\n"
                              "  max_output_tokens: 2048\n")
            output = Path(directory) / "runs"
            task = ROOT / "benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json"
            env = dict(os.environ, FAKE_TEST_KEY="fake-private-key")
            result = subprocess.run(
                [sys.executable, "-m", "harness", "agent", "--task", str(task),
                 "--config", str(config), "--output-dir", str(output), "--max-steps", "3"],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
            )
            # A mocked "finish" without Candidate.lean must not pass the CLI.
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            run = next(output.glob("run-*"))
            summary = json.loads((run / "summary.json").read_text())
            manifest = json.loads((run / "manifest.json").read_text())
            self.assertEqual(summary["controller"], "react")
            self.assertEqual(summary["status"], "max_steps")
            self.assertIsNone(summary["solved"])
            self.assertEqual(manifest["controller"]["model"], "mock-one")
            self.assertEqual(manifest["controller"]["max_tokens"], 2048)
            self.assertEqual(manifest["controller"]["required_outputs"], ["Candidate.lean"])
            self.assertFalse(list((run / "workspace").rglob("Proofs.lean")))
            self.assertNotIn("fake-private-key", result.stdout)
            for name in ("manifest.json", "summary.json", "react-events.jsonl"):
                self.assertNotIn("fake-private-key", (run / name).read_text())


if __name__ == "__main__":
    unittest.main()

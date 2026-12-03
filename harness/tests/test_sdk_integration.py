"""Opt-in: real bundled SDK and agent loop against a local fake OpenAI endpoint.

RUN_DSH_INTEGRATION=1 python -m unittest discover -s harness/tests -v
No model credentials or external API requests are used.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from harness.interfaces import Budget, Endpoint, Settings
from harness.runner import DeepSeekRunner, distribution_version, prepare
from harness.skills import NoSkills
from harness.tasks import ROOT


@unittest.skipUnless(os.environ.get("RUN_DSH_INTEGRATION") == "1", "Set RUN_DSH_INTEGRATION=1 to run the real SDK")
class SDKIntegrationTests(unittest.TestCase):
    def test_real_runtime_custom_endpoint_and_native_tool_loop(self):
        self.assertEqual(distribution_version("deepseek-harness-sdk"), "0.2.2rc2")
        received = []
        tool_called = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, body))
                tools = [t["function"] for t in body.get("tools", [])]
                command_tool = next((t for t in tools if "command" in t.get("parameters", {}).get("properties", {})), None)
                if not tool_called and command_tool:
                    tool_called.append(command_tool["name"])
                    delta = {"role": "assistant", "content": None, "tool_calls": [{
                        "index": 0, "id": "call-local-test", "type": "function", "function": {
                            "name": command_tool["name"],
                            "arguments": json.dumps({"command": "printf 'example : True := by trivial\\n' > Candidate.lean"})}}]}
                    reason = "tool_calls"
                else:
                    delta = {"role": "assistant", "content": "Credential echo: local-fake-key\n```lean\nexample : True := by trivial\n```"}
                    reason = "stop"
                chunks = [
                    {"id": "mock", "object": "chat.completion.chunk", "created": 1, "model": body["model"],
                     "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                    {"id": "mock", "object": "chat.completion.chunk", "created": 1, "model": body["model"],
                     "choices": [{"index": 0, "delta": {}, "finish_reason": reason}],
                     "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}},
                ]
                data = "".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data.encode())))
                self.end_headers()
                self.wfile.write(data.encode())

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                settings = Settings(Endpoint("arbitrary-qwen-model-id", f"http://127.0.0.1:{server.server_port}/v1", reasoning_effort="medium"),
                                    Budget(wall_seconds=30, max_output_tokens=128), directory)
                task = next((ROOT / "benchmarks/vampi/benchmark_tasks").glob("T3*/*.json"))
                run = prepare(task, settings, NoSkills())
                with patch.dict(os.environ, {"WEBAPI_MODEL_API_KEY": "local-fake-key"}):
                    result = DeepSeekRunner().run(run, settings)
                self.assertEqual(result["status"], "completed", (run.directory / "worker.log").read_text())
                self.assertTrue(tool_called, "Runtime did not advertise a native command tool")
                self.assertGreaterEqual(len(received), 2, "Native tool loop did not continue to a second LLM request")
                self.assertTrue((run.workspace / "Candidate.lean").exists())
                self.assertTrue((run.directory / "submission.lean").exists())
                self.assertIsNone(result["solved"], "Fake Lean output must not count as a solved task")
                self.assertTrue((run.directory / "events.jsonl").read_text())
                self.assertIn("[REDACTED]", (run.directory / "response.md").read_text())
                for path, body in received:
                    self.assertEqual(path, "/v1/chat/completions")
                    self.assertEqual(body["model"], "arbitrary-qwen-model-id")
                    cap = body.get("max_tokens", body.get("max_completion_tokens"))
                    self.assertEqual(cap, 128)
                    self.assertEqual(body.get("reasoning_effort"), "medium")
                for file in [run.directory / "manifest.json", run.directory / "events.jsonl", run.directory / "worker.log", run.directory / "response.md"]:
                    self.assertNotIn("local-fake-key", file.read_text())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_real_worker_is_stopped_at_wall_deadline(self):
        release = threading.Event()

        class SlowHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                release.wait(timeout=5)
                try:
                    self.send_response(503)
                    self.end_headers()
                except OSError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                settings = Settings(Endpoint("slow-model", f"http://127.0.0.1:{server.server_port}/v1"),
                                    Budget(wall_seconds=1, max_output_tokens=128), directory)
                task = next((ROOT / "benchmarks/vampi/benchmark_tasks").glob("T3*/*.json"))
                run = prepare(task, settings, NoSkills())
                started = time.monotonic()
                with patch.dict(os.environ, {"WEBAPI_MODEL_API_KEY": "local-fake-key"}):
                    result = DeepSeekRunner().run(run, settings)
                self.assertEqual(result["status"], "timed_out")
                self.assertLess(time.monotonic() - started, 4)
                self.assertIsNone(result["solved"])
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()

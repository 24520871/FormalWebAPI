"""Fake OpenAI endpoint: ReAct does not need an external model or real key."""
from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from harness.llm_client import ChatClient, EmptyContentError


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

if __name__ == "__main__":
    unittest.main()

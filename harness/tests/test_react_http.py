"""Fake OpenAI endpoint: ReAct does not need an external model or real key."""
from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from harness.llm_client import ChatClient, EmptyContentError
from harness.translate import TRANSIENT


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
                if body["stream"]:
                    return self.respond_stream(body["messages"][0]["content"])
                count = len(received)
                if count == 1:
                    decision = {"thought": "Inspect", "action": "list_dir", "args": {"path": "."}}
                else:
                    decision = {"thought": "Observed", "action": "finish",
                                "args": {"answer": "Đã liệt kê file công khai."}}
                self.respond({"choices": [{"message": {"content": json.dumps(decision)}}]})

            def respond_stream(self, case):
                if case == "gateway error":     # HTTP 200 whose JSON body is an error, not a stream
                    return self.respond({"error": {"code": "upstream_timeout", "key": "fake-private-key"}})
                chunks = [{"choices": [{"delta": {"reasoning": "hmm"}}]}, {"choices": [{"delta": {"content": "Đã "}}]},
                          {"choices": [{"delta": {"content": "xong"}}]}]
                body = ": heartbeat\n\n" + "".join(f"data: {json.dumps(c)}\n\n" for c in chunks)
                if case != "cut":
                    body += ('data: {"model": "served", "choices": [{"delta": {}, "finish_reason": "stop"}], '
                             '"usage": {"prompt_tokens": 3}}\n\ndata: [DONE]\n\n')
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(body.encode())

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

    def stream(self, case):
        client = ChatClient(self.base, "mock-one", "fake-private-key", stream=True, reasoning_effort="off")
        return client, client.complete([{"role": "user", "content": case}], json_mode=False)

    def test_stream_is_joined_without_reasoning(self):
        client, content = self.stream("ok")
        self.assertEqual(content, "Đã xong")
        self.assertEqual(client.last_meta, {"finish_reason": "stop", "usage": {"prompt_tokens": 3}, "model": "served",
                                            "reasoning_characters": 3})
        self.assertIs(self.requests[0][1]["stream"], True)
        self.assertEqual(self.requests[0][1]["stream_options"], {"include_usage": True})
        self.assertEqual(self.requests[0][1]["reasoning_effort"], "off")

    def test_cut_stream_and_gateway_error_are_transient_errors(self):
        for case in ("cut", "gateway error"):
            with self.subTest(case), self.assertRaises(RuntimeError) as error:
                self.stream(case)
            self.assertNotIsInstance(error.exception, EmptyContentError)
            self.assertRegex(str(error.exception), TRANSIENT)
            self.assertNotIn("fake-private-key", str(error.exception))


class StreamTests(unittest.TestCase):
    """Streamed answers from a fake server."""

    def ask(self, lines, status=200):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(status)
                self.end_headers()
                self.wfile.write("\n\n".join(lines).encode())

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client = ChatClient(f"http://127.0.0.1:{server.server_port}/v1", "m", "fake-private-key", timeout=5, stream=True)
        return client.complete([{"role": "user", "content": "x"}], json_mode=False), client.last_meta

    @staticmethod
    def chunk(text=None, finish=None, **rest):
        return "data: " + json.dumps({"model": "served", "choices": [{"delta": {"content": text}, "finish_reason": finish}], **rest})

    def test_chunks_are_joined(self):
        usage = "data: " + json.dumps({"choices": [], "usage": {"completion_tokens": 2}})
        text, meta = self.ask([": keep-alive", self.chunk("Đã "), self.chunk("xong"), self.chunk(finish="stop"), usage, "data: [DONE]"])
        self.assertEqual(text, "Đã xong")
        self.assertEqual(meta, {"finish_reason": "stop", "usage": {"completion_tokens": 2}, "model": "served",
                                "reasoning_characters": 0})

    def test_a_cut_or_failed_answer_is_an_error(self):
        for lines, expected in (([self.chunk("half")], "ended early after 0 s, 4 characters"),
                                (['data: {"error": {"message": "busy"}}'], "busy"), (['{"detail": "timeout"}'], "timeout")):
            with self.assertRaisesRegex(RuntimeError, expected):
                self.ask(lines)
        with self.assertRaisesRegex(RuntimeError, "HTTP 401: no fake|HTTP 401: \\[REDACTED"):
            self.ask(["fake-private-key"], status=401)

    def test_no_content_can_be_retried(self):
        with self.assertRaises(EmptyContentError):
            self.ask([self.chunk(finish="length")])


if __name__ == "__main__":
    unittest.main()

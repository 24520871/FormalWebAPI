"""Terminal presentation and event contract tests; no LLM or sandbox is started."""
from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest
import os
import sys

from harness.progress import ProgressWriter, emit, safe_text, sdk_events
from harness.tui import DashboardState, EventTail, RunUI


class ProgressTests(unittest.TestCase):
    def test_redacts_secrets_and_neutralizes_terminal_injection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with ProgressWriter(root, secrets=("fixture-private-key",)):
                emit("action_start", step=1, action="run_command", thought="inspect",
                     args={"command": "echo fixture-private-key\x1b[2J\x1b]52;c;malicious\x07\u202etest"})
            data = (root / "progress.jsonl").read_text()
            self.assertNotIn("fixture-private-key", data)
            self.assertNotIn("malicious", data)
            event = json.loads(data)
            self.assertIn("[REDACTED]", event["args"]["command"])
            self.assertNotIn("\x1b", event["args"]["command"])
            self.assertNotIn("\u202e", event["args"]["command"])

    def test_sdk_extracts_only_returned_reasoning_and_usage(self):
        events = sdk_events({"event": {"type": "assistant/message", "data": {
            "turn": 1, "step": 2, "message": {"content": [
                {"type": "reasoning", "text": "Inspect the theorem statement."},
                {"type": "text", "text": "JSON action body"}],
                "source": {"replayState": {"signature": "private-provider-state"}}},
            "usage": {"inputTokens": 20, "outputTokens": 10, "totalTokens": 30}}}})
        self.assertEqual(events[0], {"kind": "reasoning", "text": "Inspect the theorem statement.", "source": "api_sdk_message"})
        self.assertEqual(events[1]["request_id"], "1:2")
        self.assertEqual(events[1]["totalTokens"], 30)
        self.assertNotIn("private-provider-state", json.dumps(events))
        self.assertNotIn("JSON action body", json.dumps(events))

    def test_missing_reasoning_is_never_invented_and_malformed_events_are_ignored(self):
        for payload in (None, {}, {"event": None}, {"event": {"type": "assistant/message", "data": None}},
                        {"event": {"type": "assistant/attempt", "data": {"stream": None}}}):
            with self.subTest(payload=payload):
                self.assertEqual(sdk_events(payload), [])

    def test_context_restores_after_worker_exception(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(RuntimeError), ProgressWriter(root):
                emit("error", error="inside")
                raise RuntimeError("fixture")
            emit("error", error="outside")
            self.assertEqual(len((root / "progress.jsonl").read_text().splitlines()), 1)

    def test_tail_retains_partial_unicode_json_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "progress.jsonl"
            tail = EventTail(path)
            self.assertEqual(tail.read(), [])
            data = (json.dumps({"kind": "reasoning", "text": "Kiểm tra ✓"}, ensure_ascii=False) + "\n").encode()
            cut = data.index("✓".encode()) + 1
            path.write_bytes(data[:cut])
            self.assertEqual(tail.read(), [])
            with path.open('ab') as stream:
                stream.write(data[cut:])
            self.assertEqual(tail.read()[0]["text"], "Kiểm tra ✓")
            self.assertEqual(tail.read(), [])


class DashboardTests(unittest.TestCase):
    def test_request_action_evaluator_cleanup_state_and_token_deduplication(self):
        state = DashboardState()
        state.consume({"kind": "task_start", "task": "T3", "model": "fixture", "budget": 120, "total_steps": 40})
        state.consume({"kind": "llm_request", "step": 1, "total_steps": 40, "retry": 0})
        self.assertEqual(state.phase, "Waiting for LLM")
        state.consume({"kind": "action_start", "step": 1, "action": "write_file", "thought": "Need a proof",
                       "args": {"path": "Candidate.lean", "content": "long proof"}})
        self.assertIn("did not return reasoning", state.reasoning)
        self.assertIn("Candidate.lean", state.action)
        self.assertNotIn("long proof", state.action)
        for _ in range(2):
            state.consume({"kind": "token_usage", "request_id": "1:1", "inputTokens": 20, "outputTokens": 10})
        self.assertEqual(sum(v["outputTokens"] for v in state.usage.values()), 10)
        state.consume({"kind": "evaluator_start"})
        self.assertEqual(state.evaluator, "running")
        state.consume({"kind": "evaluation_result", "status": "needs_review"})
        self.assertEqual(state.evaluator, "needs_review")
        state.consume({"kind": "sandbox_status", "role": "eval", "state": "removed"})
        self.assertEqual(state.sandboxes["eval"], "removed")

    def test_renderer_handles_small_terminal_unicode_and_long_output(self):
        class Screen:
            def __init__(self, size):
                self.size, self.output = size, []
            def getmaxyx(self): return self.size
            def erase(self): pass
            def refresh(self): pass
            def addnstr(self, y, x, text, limit): self.output.append(text[:limit])
        ui = RunUI("off", output=io.StringIO())
        ui.state.task = "T3"
        ui.state.reasoning = "Kiểm tra ✓\n" * 100
        ui.state.observation = "x" * 10000
        for size in ((10, 40), (24, 100), (40, 160)):
            screen = Screen(size)
            ui._draw(screen)
            self.assertTrue(screen.output)

    def test_plain_mode_and_off_mode_do_not_corrupt_stdout_or_start_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with ProgressWriter(root):
                emit("action_start", step=1, action="read_file", args={"path": "task.json"}, thought="Read public inputs")
            output = io.StringIO()
            ui = RunUI("off", output=output)
            ui.attach(root)
            self.assertIsNone(ui.thread)
            ui._poll(plain=True)
            self.assertIn("read_file task.json", output.getvalue())
            self.assertIn("Read public inputs", output.getvalue())

    def test_terminal_control_and_bidi_sequences_are_never_rendered(self):
        self.assertEqual(safe_text("hello\x1b[2J\x1b]52;c;bad\x07\u202eworld"), "helloworld")

    @unittest.skipUnless(os.name == 'posix', "PTY/curses smoke test requires a POSIX terminal")
    def test_real_pty_renders_reasoning_and_q_returns_through_cleanup(self):
        import fcntl
        import pty
        import select
        import struct
        import subprocess
        import termios
        import time
        script = '''
import tempfile,time
from pathlib import Path
from harness.progress import ProgressWriter,emit
from harness.tui import RunUI
try:
 with tempfile.TemporaryDirectory() as directory:
  root=Path(directory)
  with ProgressWriter(root),RunUI("on") as ui:
   ui.attach(root)
   emit("task_start",task="T3_fixture",model="fake",budget=30,total_steps=5)
   emit("reasoning",text="provider-returned reasoning fixture")
   emit("action_start",step=1,action="read_file",args={"path":"Candidate.lean"},thought="Inspect public source")
   time.sleep(15)
except KeyboardInterrupt:
 print("CLEANUP_CALLBACK_RETURNED",flush=True)
print("TERMINAL_RESTORED",flush=True)
'''
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 120, 0, 0))
        proc = subprocess.Popen([sys.executable, '-c', script], stdin=slave, stdout=slave, stderr=slave,
                                env=dict(os.environ, TERM='xterm-256color'))
        os.close(slave)
        captured, sent_quit = b'', False
        deadline = time.monotonic() + 10
        try:
            while time.monotonic() < deadline:
                ready, _, _ = select.select([master], [], [], 0.1)
                if ready:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    captured += chunk
                if b'provider-returned reasoning fixture' in captured and not sent_quit:
                    os.write(master, b'q')
                    sent_quit = True
                if proc.poll() is not None and not ready:
                    break
            proc.wait(timeout=2)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)
        self.assertEqual(proc.returncode, 0, captured.decode(errors='replace'))
        self.assertTrue(sent_quit, captured.decode(errors='replace'))
        self.assertIn(b'FORMAL VERIFICATION', captured)
        self.assertIn(b'CLEANUP_CALLBACK_RETURNED', captured)
        self.assertIn(b'TERMINAL_RESTORED', captured)

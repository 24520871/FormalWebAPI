"""Presentation and event wiring only: no model requests or sandbox execution."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
import signal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.progress import ProgressWriter, emit
from srcfa.cli import main
from srcfa.config import Config, ROOT, VerifierConfig
from srcfa.orchestrator import run_translation
from srcfa.tasks import load_task
from srcfa.tests.test_loop import UnitFakeLoopBackend
from srcfa.tests.test_loop_integration import FakeLLMForE2E
from srcfa.tests import test_nvidia_provider as nvidia_fixture
from srcfa.tui import SrcfaState, SrcfaUI


class SrcfaUITests(unittest.TestCase):
    def test_state_tracks_real_stream_activity_usage_and_case_results(self):
        state = SrcfaState()
        events = [
            {"kind": "srcfa_start", "task": "fixture", "model": "unit-model", "max_calls": 6, "remaining_s": 120},
            {"kind": "srcfa_llm_request", "call": 2, "max_calls": 6, "round": 1, "timeout_s": 60},
            {"kind": "srcfa_llm_connected", "http_status": 200, "streaming": True},
            {"kind": "srcfa_llm_stream", "phase": "reasoning", "chunks": 3, "bytes": 120, "reasoning_chars": 7, "content_chars": 0},
        ]
        for event in events:
            state.consume(event)
        self.assertEqual((state.call, state.llm, state.chunks), (2, "streaming reasoning", 3))
        self.assertFalse(state.usage)
        usage = {"kind": "srcfa_llm_complete", "call": 2, "usage": {"input_tokens": 12, "output_tokens": 9}}
        state.consume(usage)
        state.consume(usage)
        self.assertEqual(sum(v['input_tokens'] for v in state.usage.values()), 12)
        state.consume({"kind": "srcfa_suite", "planned": 3, "candidate": "unit-id", "adaptive": False})
        for index, comparison in enumerate(("MATCH", "RETURN_MISMATCH", "SOURCE_UNRESOLVED"), 1):
            state.consume({"kind": "srcfa_case_end", "index": index, "planned": 3,
                           "comparison": comparison, "confirmed": comparison != "SOURCE_UNRESOLVED"})
        self.assertEqual((state.checked, state.matched, state.mismatched, state.unresolved), (3, 1, 1, 1))
        state.consume({"kind": "srcfa_end", "status": "INFRA_ERROR", "reason": "PROVIDER_TIMEOUT"})
        self.assertIn("PROVIDER_TIMEOUT", state.phase)

    def test_plain_output_has_waiting_heartbeat_off_mode_is_silent(self):
        for mode in ("auto", "off"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                output = io.StringIO()
                with ProgressWriter(Path(temp)), SrcfaUI(mode, output=output) as ui:
                    ui.attach(Path(temp))
                    emit("srcfa_llm_request", call=1, max_calls=6, round=0, timeout_s=120)
                    ui._poll(plain=mode != "off")
                    ui.last_heartbeat -= 11
                    ui._poll(plain=mode != "off")
                if mode == "off":
                    self.assertEqual(output.getvalue(), "")
                    self.assertIsNone(ui.thread)
                else:
                    self.assertIn("LLM call 1/6", output.getvalue())
                    self.assertIn("waiting for HTTP response", output.getvalue())
                    self.assertIn("last event", output.getvalue())

    def test_renderer_resizes_and_neutralizes_terminal_control_characters(self):
        class Screen:
            def __init__(self, size): self.size, self.lines = size, []
            def getmaxyx(self): return self.size
            def erase(self): pass
            def refresh(self): pass
            def addnstr(self, y, x, text, count):
                self.lines.append(text[:count])
        ui = SrcfaUI("off", output=io.StringIO())
        ui.state.task = "unit\x1b[2J\u202efixture"
        for size in ((3, 20), (24, 100), (40, 150)):
            screen = Screen(size)
            ui._draw(screen)
            self.assertIn("SRCFA", screen.lines[0])
            self.assertNotIn("\x1b", "".join(screen.lines))
            self.assertNotIn("\u202e", "".join(screen.lines))

    def test_quit_requests_interrupt_in_main_thread_for_normal_cleanup(self):
        class Screen:
            def nodelay(self, value): pass
            def getch(self): return ord('q')
        ui = SrcfaUI("off", output=io.StringIO())
        with patch("curses.curs_set"), patch.object(ui, "_draw"), patch.object(ui, "_poll"), \
                patch("harness.tui.os.kill", side_effect=lambda *args: ui.stop.set()) as kill:
            ui._screen(Screen())
        kill.assert_called_once_with(os.getpid(), signal.SIGINT)
        self.assertTrue(ui.cancel_requested)

    def test_cli_tui_keeps_stdout_json_and_reports_terminal_status_on_stderr(self):
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "dev.yaml"
            config.write_text("schema_version: 1\noutput_dir: " + temp + "/runs\n")
            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = main(["run", "--task", str(ROOT / "benchmarks/pure/access/task.yaml"),
                             "--config", str(config), "--tui", "auto"])
            self.assertEqual(code, 4)
            self.assertEqual(json.loads(stdout.getvalue())["status"], "UNSUPPORTED")
            self.assertIn("Finished: UNSUPPORTED", stderr.getvalue())

    def test_orchestrator_progress_closes_on_interrupt_and_matches_unit_loop(self):
        loaded = load_task(ROOT / "benchmarks/pure/access/task.yaml")
        for bodies, expected in [(["INTERRUPT"], "INTERRUPTED"), (["arg2 || (arg0 == arg1)"], "ACCEPTED_EMPIRICAL")]:
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as temp:
                config = Config(schema_version=1, output_dir=temp,
                                verifier=VerifierConfig(fixed_dev_cases=16, adaptive_case_budget=4, shrink_executions=0))
                with patch("srcfa.orchestrator.RealSandboxBackend", UnitFakeLoopBackend):
                    result = run_translation(loaded, config, provider=FakeLLMForE2E(bodies))
                events = [json.loads(line) for line in (Path(result["directory"]) / "progress.jsonl").read_text().splitlines()]
                self.assertEqual(events[-1]["status"], expected)
                self.assertTrue(any(e['kind'] == 'srcfa_llm_request' for e in events))
                if expected == "ACCEPTED_EMPIRICAL":
                    self.assertTrue(any(e['kind'] == 'srcfa_case_end' for e in events))
                before = len(events)
                emit("outside-run")
                self.assertEqual(len((Path(result["directory"]) / "progress.jsonl").read_text().splitlines()), before)

    def test_mocked_provider_emits_stream_activity_before_completion_without_text(self):
        fixture = nvidia_fixture.NvidiaProviderTests()
        fixture.setUp()
        with tempfile.TemporaryDirectory() as temp, ProgressWriter(Path(temp)):
            class ObservedResponse(nvidia_fixture.StreamResponse):
                def readline(self, *args):
                    events = (Path(temp) / "progress.jsonl").read_text()
                    # Before the answer is consumed, the reasoning delta is observable.
                    if b'"REA"' in self.getvalue()[self.tell():self.tell()+100]:
                        self.assert_activity = '"phase": "reasoning"' in events
                    return super().readline(*args)
            response = ObservedResponse(fixture.raw())
            with patch.dict(os.environ, {"UNIT_NVIDIA_KEY": "unit-secret"}), patch("srcfa.agents.provider.build_opener") as build:
                build.return_value.open.return_value = response
                fixture.provider.complete(fixture.messages, max_output_tokens=8192, timeout_s=10)
            data = (Path(temp) / "progress.jsonl").read_text()
            self.assertTrue(response.assert_activity)
            self.assertIn('"phase": "reasoning"', data)
            self.assertIn('"phase": "content"', data)
            self.assertNotIn("private thought", data)
            self.assertNotIn("READY", data)
            self.assertNotIn("unit-secret", data)

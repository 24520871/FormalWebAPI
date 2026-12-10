"""Read-only live terminal dashboard. It never executes tools or reads credentials."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
import textwrap

from .progress import safe_text


@dataclass
class DashboardState:
    task: str = "Waiting"
    model: str = ""
    phase: str = "Preparing"
    step: int = 0
    model_steps: int = 0
    tool_calls: int = 0
    total_steps: int = 0
    task_index: int = 1
    task_count: int = 1
    started: float = field(default_factory=time.monotonic)
    budget: float = 0
    reasoning: str = "Waiting for reasoning returned by the API/SDK."
    rationale: str = ""
    action: str = ""
    observation: str = ""
    evaluator: str = "not_evaluated"
    sandboxes: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)
    timeline: deque = field(default_factory=lambda: deque(maxlen=200))

    def consume(self, event: dict):
        kind = event.get("kind")
        if kind == "task_start":
            self.task, self.model = event["task"], event["model"]
            self.budget, self.total_steps = event["budget"], event["total_steps"]
            self.task_index, self.task_count = event.get("task_index", 1), event.get("task_count", 1)
        elif kind == "sandbox_status":
            self.sandboxes[event["role"]] = event["state"]
            self.phase = "Sandbox " + event["state"]
        elif kind == "llm_request":
            self.phase, self.step = "Waiting for LLM", event["step"]
            self.model_steps = event['step']
            self.reasoning, self.rationale = "Waiting for reasoning returned by the API/SDK.", ""
        elif kind == "reasoning":
            self.reasoning = event["text"]
        elif kind == 'assistant_update':
            self.rationale = event['text']
        elif kind == "token_usage":
            self.usage[event["request_id"]] = event
        elif kind == "action_start":
            self.phase, self.step = "Executing " + event["action"], event["step"]
            self.tool_calls = event['step']
            self.rationale = event.get("thought") or self.rationale
            args = dict(event.get("args", {}))
            for key in ("content", "old_text", "new_text"):
                if isinstance(args.get(key), str):
                    args[key] = f"<{len(args[key])} characters; full text in progress.jsonl>"
            self.action = event["action"] + "\n" + json.dumps(args, ensure_ascii=False, indent=2)
            if self.reasoning.startswith("Waiting for reasoning"):
                self.reasoning = "The API/SDK did not return reasoning for this response."
        elif kind == "action_result":
            observation = event["observation"]
            text = [observation[k] for k in ("error", "stdout", "stderr", "content")
                    if isinstance(observation.get(k), str) and observation[k]]
            self.observation = "\n".join(text) if text else json.dumps(observation, ensure_ascii=False, indent=2)
            self.phase = "Action completed" if event["observation"].get("ok") else "Action rejected / failed"
        elif kind == "evaluator_start":
            self.phase, self.evaluator = "Evaluating submission", "running"
        elif kind == "evaluator_command_start":
            self.phase = "Evaluator: " + event["check"]
            self.observation = event["command"]
        elif kind == "evaluator_command_result":
            self.observation = event.get("output", "")
        elif kind == "evaluation_result":
            self.evaluator = event["status"]
            self.phase = "Evaluator: " + event["status"]
        elif kind == "retry":
            self.phase = "Retrying model response"
            self.observation = event["error"]
        elif kind == "worker_end":
            self.phase = event["status"]
        elif kind == "task_end":
            self.phase = event["execution_status"]
            self.evaluator = event.get("evaluation_status", self.evaluator)
        elif kind == "error":
            self.phase = "Error"
            self.observation = event["error"]
        label = self.describe(event)
        if label:
            self.timeline.append(time.strftime("%H:%M:%S", time.localtime(event.get("time", time.time()))) + " " + label)

    @staticmethod
    def describe(event: dict) -> str:
        kind = event.get("kind")
        if kind == "sandbox_status":
            return f"Sandbox {event['role']}: {event['state']}"
        if kind == "llm_request":
            return f"Step {event['step']}/{event['total_steps']}: requesting LLM (retry {event['retry']})"
        if kind == "action_start":
            args = event.get("args", {})
            target = args.get("command", args.get("path", ""))
            return f"Step {event['step']}: {event['action']} {str(target)[:160]}"
        if kind == "action_result":
            return f"Step {event['step']}: {'OK' if event['observation'].get('ok') else 'FAILED'}"
        if kind in {"evaluator_command_start", "evaluator_command_result"}:
            return "Evaluator " + event["check"] + (f" exit={event['exit_code']}" if "exit_code" in event else " running")
        if kind == "evaluation_result":
            return "Evaluation: " + event["status"]
        if kind in {"error", "retry"}:
            return kind + ": " + event["error"][:180]
        if kind == "task_start":
            return "Started " + event["task"]
        if kind == "task_end":
            return "Finished: " + event["execution_status"] + " / " + event.get("evaluation_status", "not_evaluated")
        return ""


class EventTail:
    def __init__(self, path: Path):
        self.path, self.offset, self.pending = path, 0, b""

    def read(self) -> list[dict]:
        try:
            with self.path.open("rb") as stream:
                if os.fstat(stream.fileno()).st_size < self.offset:
                    self.offset, self.pending = 0, b""
                stream.seek(self.offset)
                chunk = stream.read(256 * 1024)
                self.offset = stream.tell()
        except FileNotFoundError:
            return []
        lines = (self.pending + chunk).split(b"\n")
        self.pending = lines.pop()
        if len(self.pending) > 256 * 1024:
            self.pending = b""
        result = []
        for line in lines:
            try:
                event = json.loads(line)
                if isinstance(event, dict) and isinstance(event.get("kind"), str):
                    result.append(event)
            except (ValueError, UnicodeError):
                pass
        return result


class RunUI:
    def __init__(self, mode: str = "auto", *, output=None):
        self.output = output or sys.stderr
        self.fullscreen = mode != "off" and self.output.isatty() and sys.stdin.isatty() and os.environ.get("TERM", "") not in {"", "dumb"}
        self.mode, self.results, self.state = mode, [], DashboardState()
        self.defer_json = self.fullscreen
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.tail, self.thread = None, None
        self.reasoning_visible, self.scroll = True, 0
        self.cancel_requested = False
        self.directory = ""

    def __enter__(self):
        return self

    def attach(self, directory: Path):
        self._poll(plain=not self.fullscreen and self.mode != "off")
        with self.lock:
            self.state, self.tail = DashboardState(), EventTail(directory / "progress.jsonl")
            self.directory, self.scroll = str(directory), 0
        if self.thread is None and self.mode != "off":
            self.thread = threading.Thread(target=self._run, name="verification-tui", daemon=True)
            self.thread.start()

    def _poll(self, plain=False):
        with self.lock:
            events = self.tail.read() if self.tail else []
            for event in events:
                try:
                    self.state.consume(event)
                except (KeyError, ValueError, TypeError):
                    continue
                if plain:
                    label = self.state.describe(event)
                    if label:
                        self.output.write(safe_text(label) + "\n")
                    if event.get("kind") == "action_start" and event.get("thought"):
                        self.output.write("  Rationale: " + safe_text(event["thought"])[:1000] + "\n")
            if plain and events:
                self.output.flush()

    def _run(self):
        if self.fullscreen:
            try:
                import curses
                curses.wrapper(self._screen)
                return
            except Exception:
                # Terminal failure only changes presentation, never the benchmark.
                self.fullscreen = False
        while not self.stop.is_set():
            self._poll(plain=True)
            self.stop.wait(0.1)
        self._poll(plain=True)

    def _screen(self, screen):
        import curses
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        screen.nodelay(True)
        while not self.stop.is_set():
            self._poll()
            with self.lock:
                self._draw(screen)
            key = screen.getch()
            if key in (ord('q'), 3) and not self.cancel_requested:
                # The main thread owns SDK cancellation and sandbox cleanup.
                self.cancel_requested = True
                os.kill(os.getpid(), signal.SIGINT)
            elif key == ord('r'):
                self.reasoning_visible = not self.reasoning_visible
            elif key in (curses.KEY_UP, curses.KEY_PPAGE):
                self.scroll += 1 if key == curses.KEY_UP else 5
            elif key in (curses.KEY_DOWN, curses.KEY_NPAGE):
                self.scroll = max(0, self.scroll - (1 if key == curses.KEY_DOWN else 5))
            elif key == ord('g'):
                self.scroll = 0
            self.stop.wait(0.1)

    def _draw(self, screen):
        screen.erase()
        height, width = screen.getmaxyx()
        def put(y, x, value, limit=None):
            if y < 0 or y >= height or x >= width - 1:
                return
            try:
                screen.addnstr(y, x, safe_text(str(value)), max(0, min(limit or width, width-x-1)))
            except Exception:
                # Resizing or a wide glyph at the edge must never abort a run.
                pass
        if height < 18 or width < 65:
            put(0, 0, "Formal verification: enlarge terminal (65x18 minimum). q: stop and clean up")
            put(2, 0, self.state.phase)
            screen.refresh()
            return
        s = self.state
        elapsed = time.monotonic() - s.started
        usage_in = sum(u.get('inputTokens', 0) for u in s.usage.values())
        usage_out = sum(u.get('outputTokens', 0) for u in s.usage.values())
        tokens = f"{usage_in}/{usage_out}" if s.usage else "not reported"
        put(0, 0, "FORMAL VERIFICATION | DeepSeek Harness SDK / ReAct")
        put(1, 0, f"Task {s.task_index}/{s.task_count}: {s.task} | Model: {s.model}")
        put(2, 0, f"Phase: {s.phase} | LLM {s.model_steps}/{s.total_steps} Tools {s.tool_calls}/{s.total_steps} | Left {max(0,s.budget-elapsed):.0f}s")
        put(3, 0, f"Agent: {s.sandboxes.get('agent','pending')} | Evaluator: {s.sandboxes.get('eval','pending')} | Result: {s.evaluator}")
        put(4, 0, f"API tokens in/out: {tokens} | Artifacts: {self.directory}")
        reasoning_height = max(4, (height - 8) // 3)
        detail_height = max(4, (height - 8) // 3)
        def panel(y, x, h, w, title, content, scroll=0):
            put(y, x, "+ " + title + " " + "-" * w, w)
            lines = []
            for line in safe_text(content).splitlines():
                lines.extend(textwrap.wrap(line, max(1, w-2), replace_whitespace=False) or [""])
            bottom = max(0, len(lines)-scroll)
            view = lines[max(0, bottom-h+1):bottom]
            for i, line in enumerate(view):
                put(y+1+i, x+1, line, w-2)
        reason = (s.reasoning if self.reasoning_visible else "API reasoning hidden (r to show).")
        if s.rationale:
            reason += "\n\nModel update: " + s.rationale
        panel(6, 0, reasoning_height, width, "API reasoning / model update (SDK snapshot)", reason, self.scroll)
        y = 6 + reasoning_height
        half = width // 2
        panel(y, 0, detail_height, half, "Action", s.action)
        panel(y, half, detail_height, width-half, "Observation / evaluator diagnostics", s.observation)
        y += detail_height
        panel(y, 0, max(2, height-y-2), width, "Timeline", "\n".join(s.timeline))
        put(height-1, 0, "r: reasoning | Up/Down/PgUp/PgDn: scroll reasoning | g: follow | q/Ctrl-C: stop + cleanup")
        screen.refresh()

    def __exit__(self, *exc):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)

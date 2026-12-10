"""SRCFA presentation over the shared read-only terminal/event-tail infrastructure."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import threading
import time

from harness.progress import safe_text
from harness.tui import EventTail, RunUI


STAGES = {
    "ANALYZE": "Analyzing source / preparing workers",
    "TRANSLATE": "Translating", "REPAIR": "Repairing candidate",
    "POLICY_CHECK": "Checking candidate policy", "COMPILE": "Compiling Lean",
    "DEPENDENCY_AUDIT": "Auditing Lean dependencies", "INTERFACE_CHECK": "Building trusted runner",
    "SEMANTIC_CHECK": "Checking Python / Lean agreement", "SELECT": "Selecting candidate",
    "ADAPTIVE_SEARCH": "Preparing adaptive cases", "SHRINK_COUNTEREXAMPLE": "Shrinking counterexample",
    "FREEZE": "Freezing accepted implementation", "REPORT": "Publishing results",
    "INTERRUPTED": "Interrupted",
}


@dataclass
class SrcfaState:
    task: str = "Preparing"
    model: str = ""
    phase: str = "Preparing run"
    started: float = field(default_factory=time.monotonic)
    phase_started: float = field(default_factory=time.monotonic)
    last_event: float = field(default_factory=time.time)
    budget: float = 0
    call: int = 0
    max_calls: int = 0
    llm: str = "idle"
    chunks: int = 0
    received_bytes: int = 0
    reasoning_chars: int = 0
    content_chars: int = 0
    usage: dict = field(default_factory=dict)
    sandboxes: dict = field(default_factory=dict)
    worker: str = "Waiting"
    case_id: str = ""
    checked: int = 0
    planned: int = 0
    matched: int = 0
    mismatched: int = 0
    unresolved: int = 0
    result: str = "running"
    timeline: deque = field(default_factory=lambda: deque(maxlen=100))

    def set_phase(self, value):
        if value != self.phase:
            self.phase, self.phase_started = value, time.monotonic()

    def consume(self, event):
        kind = event.get("kind")
        self.last_event = event.get("time", time.time())
        if kind == "srcfa_start":
            self.task, self.model = event["task"], event["model"]
            self.budget, self.max_calls = event["remaining_s"], event["max_calls"]
            self.started = time.monotonic()
            self.result = "running"
        elif kind == "srcfa_stage":
            self.set_phase(STAGES.get(event["stage"], event["stage"]))
        elif kind == "sandbox_status":
            self.sandboxes[event["role"]] = event["state"]
            if event["state"] in {"creating", "removing", "cleanup_failed"}:
                self.set_phase("Sandbox " + event["state"])
        elif kind == "srcfa_llm_request":
            self.call, self.max_calls = event["call"], event["max_calls"]
            self.llm = "waiting for HTTP response"
            self.chunks = self.received_bytes = self.reasoning_chars = self.content_chars = 0
            self.set_phase("Waiting for LLM")
        elif kind == "srcfa_llm_connected":
            self.llm = "HTTP connected; waiting for stream" if event["streaming"] else "HTTP connected; reading response"
        elif kind == "srcfa_llm_stream":
            self.llm = {"reasoning": "streaming reasoning", "content": "streaming answer"}.get(event["phase"], "receiving stream")
            self.chunks, self.received_bytes = event["chunks"], event["bytes"]
            self.reasoning_chars, self.content_chars = event["reasoning_chars"], event["content_chars"]
        elif kind == "srcfa_llm_complete":
            self.llm = "complete" if event["usage"] is not None else "complete; usage unknown"
            if event["usage"] is not None:
                self.usage[event["call"]] = event["usage"]
        elif kind == "srcfa_worker":
            self.worker = f"{event['worker']} {event['operation']}: {event['status']}"
        elif kind == "srcfa_suite":
            self.planned = event["planned"]
            self.checked = self.matched = self.mismatched = self.unresolved = 0
            self.set_phase("Checking adaptive/common corpus" if event["adaptive"] else "Checking development corpus")
        elif kind == "srcfa_case_start":
            self.case_id = event["case_id"]
        elif kind == "srcfa_case_end":
            self.checked = event["index"]
            comparison = event["comparison"]
            if comparison == "MATCH" and event["confirmed"]:
                self.matched += 1
            elif comparison in {"RETURN_MISMATCH", "TYPE_MISMATCH"} and event["confirmed"]:
                self.mismatched += 1
            else:
                self.unresolved += 1
        elif kind == "srcfa_end":
            self.result = event["status"]
            if self.llm.startswith(("waiting", "streaming", "receiving", "HTTP")):
                self.llm = "interrupted" if self.result == "INTERRUPTED" else "stopped: " + self.result
            self.set_phase(self.result + (": " + event["reason"] if event.get("reason") else ""))
        label = self.describe(event)
        if label:
            self.timeline.append(time.strftime("%H:%M:%S", time.localtime(self.last_event)) + " " + label)

    @staticmethod
    def describe(event):
        kind = event.get("kind")
        if kind == "srcfa_start":
            return f"SRCFA {event['task']} | {event['model']}"
        if kind == "srcfa_stage":
            return STAGES.get(event["stage"], event["stage"])
        if kind == "srcfa_llm_request":
            return f"LLM call {event['call']}/{event['max_calls']} (repair round {event['round']}), timeout {event['timeout_s']:.0f}s"
        if kind == "srcfa_llm_connected":
            return f"LLM HTTP {event['http_status']}; reading {'SSE stream' if event['streaming'] else 'response'}"
        if kind == "srcfa_llm_stream":
            return f"LLM {event['phase']}: {event['chunks']} chunks, {event['bytes']} bytes, reasoning/answer chars {event['reasoning_chars']}/{event['content_chars']}"
        if kind == "srcfa_llm_complete":
            u = event["usage"]
            return f"LLM complete; tokens in/out {u['input_tokens']}/{u['output_tokens']}" if u else "LLM complete; usage unknown"
        if kind == "sandbox_status":
            return f"Sandbox {event['role']}: {event['state']}"
        if kind == "srcfa_suite":
            return f"Checking {event['planned']} cases | candidate {event['candidate'][:23]}"
        if kind == "srcfa_case_end":
            return f"Case {event['index']}/{event['planned']}: {event['comparison']}"
        if kind == "srcfa_selection":
            return "Selection: " + event["decision"]
        if kind == "srcfa_notice":
            return event["message"]
        if kind == "srcfa_end":
            return "Finished: " + event["status"] + (" / " + event["reason"] if event.get("reason") else "")
        return ""


class SrcfaUI(RunUI):
    """Curses dashboard on a TTY; progress lines and heartbeats otherwise."""
    def __init__(self, mode="auto", *, output=None):
        super().__init__(mode, output=output)
        self.state = SrcfaState()
        self.last_heartbeat = time.monotonic()

    def attach(self, directory: Path):
        with self.lock:
            self.state, self.tail = SrcfaState(), EventTail(directory / "progress.jsonl")
            self.directory = str(directory)
        if self.thread is None and self.mode != "off":
            self.thread = threading.Thread(target=self._run, name="srcfa-tui", daemon=True)
            self.thread.start()

    def _poll(self, plain=False):
        super()._poll(plain=plain)
        now = time.monotonic()
        if plain and now - self.last_heartbeat >= 10:
            with self.lock:
                s = self.state
                if s.result == "running":
                    age = max(0, time.time() - s.last_event)
                    self.output.write(safe_text(f"[SRCFA {now-s.started:.0f}s] {s.phase} | LLM {s.llm} | last event {age:.0f}s ago | {s.worker}\n"))
                    self.output.flush()
            self.last_heartbeat = now

    def _draw(self, screen):
        screen.erase()
        height, width = screen.getmaxyx()
        def put(y, value):
            if y >= height - 1:
                return
            try:
                screen.addnstr(y, 0, safe_text(str(value)), max(0, width - 1))
            except Exception:
                pass  # Terminal resizing must not affect the run.
        s = self.state
        now = time.monotonic()
        spinner = "|/-\\"[int(now * 4) % 4] if s.result == "running" else "*"
        put(0, f"{spinner} SRCFA | Python -> Lean | {s.result}")
        put(1, f"Task: {s.task} | Model: {s.model}")
        put(2, f"Phase: {s.phase} ({now-s.phase_started:.0f}s) | Elapsed {now-s.started:.0f}s | Left {max(0,s.budget-(now-s.started)):.0f}s")
        put(3, f"LLM {s.call}/{s.max_calls}: {s.llm} | Last event {max(0,time.time()-s.last_event):.1f}s ago")
        put(4, f"Received: {s.chunks} chunks / {s.received_bytes} bytes | Reasoning/answer: {s.reasoning_chars}/{s.content_chars} chars")
        usage_in = sum(u['input_tokens'] for u in s.usage.values())
        usage_out = sum(u['output_tokens'] for u in s.usage.values())
        put(5, f"API tokens in/out (reported): {usage_in}/{usage_out}" if s.usage else "API tokens: awaiting usage from provider")
        put(6, f"Python sandbox: {s.sandboxes.get('agent','pending')} | Lean sandbox: {s.sandboxes.get('eval','pending')}")
        put(7, f"Worker: {s.worker}")
        put(8, f"Cases: {s.checked}/{s.planned} | Match {s.matched} | Mismatch {s.mismatched} | Unresolved {s.unresolved}")
        put(9, f"Current case: {s.case_id or '-'}")
        put(10, f"Artifacts: {self.directory}")
        put(12, "Recent events (Up/Down: scroll, g: follow)")
        count = max(0, height - 15)
        lines = list(s.timeline)
        end = max(0, len(lines) - self.scroll)
        for row, line in enumerate(lines[max(0, end-count):end], 13):
            put(row, line)
        try:
            screen.addnstr(height-1, 0, "q / Ctrl-C: stop and clean up sandboxes", max(0, width-1))
        except Exception:
            pass
        screen.refresh()

    def __exit__(self, *exc):
        super().__exit__(*exc)
        self._poll(plain=not self.fullscreen and self.mode != "off")

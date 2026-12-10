"""Small, redacted event feed shared by controller, SDK worker and terminal monitor."""
from __future__ import annotations

from contextvars import ContextVar
import json
import os
from pathlib import Path
import re
import threading
import time
import unicodedata

_current = ContextVar("verification_progress", default=None)
_ansi = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]")


def safe_text(value: str) -> str:
    """Provider/tool text is data, including terminal escape and bidi characters."""
    value = _ansi.sub("", value)
    return "".join(c for c in value if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cf"}).expandtabs(4)


class ProgressWriter:
    def __init__(self, directory: Path, *, secrets: tuple[str, ...] = ()):
        self.path = directory / "progress.jsonl"
        self.secrets = tuple(secret for secret in secrets if secret)
        self.lock = threading.Lock()

    def __enter__(self):
        self.fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        self.token = _current.set(self)
        return self

    def __exit__(self, *exc):
        _current.reset(self.token)
        os.close(self.fd)

    def write(self, kind: str, **fields):
        def clean(value):
            if isinstance(value, str):
                for secret in self.secrets:
                    value = value.replace(secret, "[REDACTED]")
                return safe_text(value)[:32000]
            if isinstance(value, dict):
                return {clean(str(k)): clean(v) for k, v in value.items()}
            if isinstance(value, (tuple, list)):
                return [clean(v) for v in value[:200]]
            return value
        event = {"time": time.time(), "kind": kind, **clean(fields)}
        line = (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")
        with self.lock:
            os.write(self.fd, line)


def emit(kind: str, **fields):
    writer = _current.get()
    if writer is not None:
        writer.write(kind, **fields)


def sdk_events(payload: dict) -> list[dict]:
    """Read SDK 0.2.2rc2 public message blocks, never private replay state/signatures."""
    if not isinstance(payload, dict):
        return []
    event = payload.get("event", {})
    if not isinstance(event, dict):
        return []
    kind, data = event.get("type"), event.get("data", {})
    if kind not in {"assistant/message", "assistant/attempt"} or not isinstance(data, dict):
        return []
    result = []
    message = data.get("message", {})
    content = message.get("content", []) if isinstance(message, dict) else []
    reasoning = "".join(block.get("text", "") for block in content
                        if isinstance(block, dict) and block.get("type") == "reasoning"
                        and isinstance(block.get("text"), str)) if isinstance(content, list) else ""
    if reasoning:
        result.append({"kind": "reasoning", "text": reasoning, "source": "api_sdk_message"})
    if isinstance(content, list) and any(isinstance(b, dict) and b.get('type') == 'tool-call' for b in content):
        public_text = ''.join(b.get('text', '') for b in content
                              if isinstance(b, dict) and b.get('type') == 'text' and isinstance(b.get('text'), str))
        if public_text:
            result.append({'kind': 'assistant_update', 'text': public_text})
    usage = data.get("usage")
    if not isinstance(usage, dict):
        stream = data.get("stream")
        for item in stream if isinstance(stream, list) else []:
            chunk = item.get("chunk", {}) if isinstance(item, dict) else {}
            if chunk.get("type") == "usage":
                usage = chunk.get("usage")
    if isinstance(usage, dict):
        counts = {key: value for key, value in usage.items()
                  if key in {"inputTokens", "outputTokens", "totalTokens"}
                  and type(value) is int and value >= 0}
        if counts:
            result.append({"kind": "token_usage", "request_id": f"{data.get('turn')}:{data.get('step')}",
                           **counts})
    return result

"""Read OpenAI-compatible SSE and assemble a single assistant message."""
from __future__ import annotations

import io
import json
import os
from collections.abc import Callable, Iterable, Iterator
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .interfaces import Settings


def sse_data(lines: Iterable[str]) -> Iterator[str]:
    """Collect data fields up to an empty line; ignore comments and other fields."""
    data = []
    for line in lines:
        line = line.rstrip("\r\n")
        if not line:
            if data:
                yield "\n".join(data)
                data = []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        if field == "data":
            data.append(value[1:] if value.startswith(" ") else value)
    if data:
        # A final unframed event is incomplete, even if its JSON happens to parse.
        raise ValueError("Incomplete SSE event at end of stream")


def collect_completion(lines: Iterable[str], on_content: Callable[[str], None] | None = None) -> dict:
    """Join content/reasoning/tool argument deltas, preserving whitespace and usage."""
    content, reasoning = [], []
    tools: dict[int, dict] = {}
    result = {"object": "chat.completion", "choices": []}
    finish_reason = None
    saw_choice = done = False
    for data in sse_data(lines):
        if data == "[DONE]":
            done = True
            break
        try:
            chunk = json.loads(data)
        except json.JSONDecodeError as error:
            raise ValueError("Invalid JSON in SSE data") from error
        if not isinstance(chunk, dict):
            raise ValueError("SSE chunk must be a JSON object")
        if chunk.get("error"):
            raise ValueError(f"LLM stream error: {chunk['error']}")
        for field in ("id", "created", "model", "system_fingerprint"):
            if field in chunk:
                result[field] = chunk[field]
        if chunk.get("usage") is not None:
            result["usage"] = chunk["usage"]
        for choice in chunk.get("choices", []):
            if choice.get("index", 0) != 0:
                continue
            saw_choice = True
            delta = choice.get("delta") or {}
            text = delta.get("content")
            if text is not None:
                if not isinstance(text, str):
                    raise ValueError("delta.content must be a string or null")
                content.append(text)
                if text and on_content is not None:
                    on_content(text)
            thought = delta.get("reasoning_content")
            if thought is None:
                thought = delta.get("reasoning")
            if thought is not None:
                if not isinstance(thought, str):
                    raise ValueError("Reasoning delta must be a string or null")
                reasoning.append(thought)
            for part in delta.get("tool_calls") or []:
                index = part["index"]
                tool = tools.setdefault(index, {"type": "function", "function": {"name": "", "arguments": ""}})
                if "id" in part:
                    tool["id"] = part["id"]
                if "type" in part:
                    tool["type"] = part["type"]
                function = part.get("function") or {}
                for field in ("name", "arguments"):
                    tool["function"][field] += function.get(field) or ""
            if choice.get("finish_reason") is not None:
                finish_reason = choice["finish_reason"]
    if not saw_choice:
        raise ValueError("LLM stream returned no assistant choice")
    if not done and finish_reason is None:
        raise ValueError("LLM stream ended before completion")
    message = {"role": "assistant", "content": "".join(content)}
    if reasoning:
        message["reasoning_content"] = "".join(reasoning)
    if tools:
        message["tool_calls"] = [tools[index] for index in sorted(tools)]
    result["choices"] = [{"index": 0, "message": message, "finish_reason": finish_reason}]
    return result


def chat_completion(settings: Settings, prompt: str, on_content: Callable[[str], None] | None = None) -> dict:
    endpoint = settings.endpoint
    key = os.environ.get(endpoint.api_key_env)
    if not key:
        raise ValueError(f"Set environment variable {endpoint.api_key_env}")
    payload = {
        "model": endpoint.model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": settings.budget.max_output_tokens,
        "stream": True,
    }
    if endpoint.reasoning_effort is not None:
        payload["reasoning_effort"] = endpoint.reasoning_effort
    request = Request(
        endpoint.base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 "Accept": "text/event-stream", "User-Agent": "FormalWebAPI/1.0"},
    )
    try:
        with urlopen(request, timeout=settings.budget.wall_seconds) as response:
            if response.headers.get_content_type() != "text/event-stream":
                raise ValueError("Expected text/event-stream from streaming LLM request")
            # Universal newlines and UTF-8 decoding work across fragmented HTTP reads.
            with io.TextIOWrapper(response, encoding="utf-8-sig", newline=None) as lines:
                return collect_completion(lines, on_content)
    except HTTPError as error:
        with error:
            detail = error.read(2000).decode("utf-8", errors="replace")
        raise ValueError(f"LLM HTTP {error.code}: {detail}".replace(key, "[REDACTED]")) from error
    except (OSError, ValueError) as error:
        raise ValueError(str(error).replace(key, "[REDACTED]")) from error

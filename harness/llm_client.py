"""Small OpenAI-compatible HTTP client, independent of the DeepSeek SDK."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from http.client import HTTPException
from pathlib import Path

from .chat import collect_completion


class EmptyContentError(RuntimeError):
    """The provider returned no actionable text; retrying may help, but is bounded."""


def parse_response(raw: bytes) -> dict:
    """A JSON response, or an SSE stream joined into the same shape. Gateways may answer a stream with a JSON error."""
    text = raw.decode("utf-8-sig")
    return json.loads(text) if text.lstrip().startswith("{") else collect_completion(io.StringIO(text))


class ChatClient:
    """`stream`: long answers need it on gateways that cut a silent connection (llm.uithacking.club: after 300 s)."""

    def __init__(self, base_url: str, model: str, api_key: str, *,
                 temperature: float = 0.1, max_tokens: int = 8192,
                 timeout: float = 120, stream: bool = False, reasoning_effort: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout      # one request; when streaming: silence between two chunks
        self.reasoning_effort = reasoning_effort    # sent only when set; a server may ignore it
        self.stream = stream        # keeps a slow answer alive through a proxy that cuts silent requests

    def _request(self, method: str, suffix: str, payload: dict | None = None) -> dict:
        url = self.base_url + suffix
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "User-Agent": "curl/8.5.0"}
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return parse_response(response.read())
        except urllib.error.HTTPError as error:
            # Some Cloudflare deployments challenge urllib even with identical
            # headers. curl is opt-in only for a Cloudflare 403 response.
            if error.code == 403 and error.headers.get("Server", "").lower().startswith("cloudflare") and shutil.which("curl"):
                return self._curl(method, url, body)
            detail = error.read(500).decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {error.code}: {detail.replace(self.api_key, '[REDACTED]')}") from None
        except HTTPException as error:      # the connection broke in the middle of the answer
            raise RuntimeError(f"Connection broken: {type(error).__name__}") from None
        except (OSError, ValueError) as error:
            raise RuntimeError(str(error).replace(self.api_key, "[REDACTED]")) from None

    def _stream(self, payload: dict, limit: float = 1800) -> dict:
        """Streamed chat completion, put together in the shape of a normal response."""
        request = urllib.request.Request(
            self.base_url + "/chat/completions", method="POST",
            data=json.dumps({**payload, "stream": True, "stream_options": {"include_usage": True}}, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                     "Accept": "text/event-stream", "User-Agent": "curl/8.5.0"})
        content, thinking, finish, usage, model, other, started = [], 0, None, None, None, [], time.monotonic()

        def progress() -> str:
            return f"after {time.monotonic() - started:.0f} s, {sum(map(len, content))} characters, {thinking} of reasoning"

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                for raw in response:
                    if time.monotonic() - started > limit:
                        raise RuntimeError(f"stream stopped by the client {progress()}")
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        other += [line] if line and not line.startswith(":") else []
                        continue
                    if line[5:].strip() == "[DONE]":
                        break
                    chunk = json.loads(line[5:])
                    if chunk.get("error"):
                        raise RuntimeError(f"stream error {progress()}: {json.dumps(chunk['error'])[:500]}")
                    usage, model = chunk.get("usage") or usage, chunk.get("model") or model
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        content.append(delta.get("content") or "")
                        thinking += len(delta.get("reasoning_content") or delta.get("reasoning") or "")
                        finish = choice.get("finish_reason") or finish
        except urllib.error.HTTPError as error:
            if error.code == 403 and error.headers.get("Server", "").lower().startswith("cloudflare") and shutil.which("curl"):
                return self._curl("POST", request.full_url, request.data)
            detail = error.read(500).decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {error.code}: {detail}".replace(self.api_key, "[REDACTED]")) from None
        except HTTPException as error:      # the connection broke in the middle of the answer
            raise RuntimeError(f"Connection broken {progress()}: {type(error).__name__}") from None
        except (OSError, ValueError) as error:
            raise RuntimeError(f"stream broken {progress()}: {error}".replace(self.api_key, "[REDACTED]")) from None
        if finish is None:      # never pass on an answer that was cut
            raise RuntimeError(f"stream ended early {progress()}: {' '.join(other)[:500]}".replace(self.api_key, "[REDACTED]"))
        return {"choices": [{"message": {"content": "".join(content)}, "finish_reason": finish}], "usage": usage, "model": model,
                "reasoning_characters": thinking}

    def _curl(self, method: str, url: str, body: bytes | None) -> dict:
        # Credentials go through stdin rather than argv. Payload in a private
        # temporary file: do not put a task prompt or a key on the command line.
        path: Path | None = None
        try:
            if body is not None:
                with tempfile.NamedTemporaryFile(prefix="react-http-", delete=False) as data:
                    path = Path(data.name)
                    os.chmod(path, 0o600)
                    data.write(body)
            config = "\n".join([
                "silent", "show-error", "fail-with-body",
                f"max-time = {max(1, int(self.timeout))}",
                f"request = {json.dumps(method)}",
                f"url = {json.dumps(url)}",
                f"header = {json.dumps('Authorization: Bearer ' + self.api_key)}",
                'header = "Content-Type: application/json"',
                'header = "Accept: application/json, text/event-stream"',
                *([f"data-binary = {json.dumps('@' + str(path))}"] if path else []),
            ]) + "\n"
            result = subprocess.run(["curl", "--config", "-"], input=config,
                                    capture_output=True, text=True, encoding="utf-8", timeout=self.timeout + 2)
            if result.returncode:
                raise RuntimeError(f"curl failed ({result.returncode}): "
                                   + result.stderr[:500].replace(self.api_key, "[REDACTED]"))
            return parse_response(result.stdout.encode("utf-8"))
        except (OSError, subprocess.TimeoutExpired, ValueError) as error:
            raise RuntimeError(str(error).replace(self.api_key, "[REDACTED]")) from None
        finally:
            if path:
                path.unlink(missing_ok=True)

    def resolve_model(self) -> str:
        if self.model:
            return self.model
        models = self._request("GET", "/models").get("data", [])
        ids = [item["id"] for item in models if isinstance(item, dict) and isinstance(item.get("id"), str)]
        if len(ids) != 1:
            raise ValueError(f"Specify a model ID; /models returned {len(ids)} choices")
        self.model = ids[0]
        return self.model

    def complete(self, messages: list[dict], *, json_mode: bool = True) -> str:
        payload = {
            "model": self.resolve_model(), "messages": messages, "temperature": self.temperature,
            "max_tokens": self.max_tokens, "stream": self.stream,
            **({"stream_options": {"include_usage": True}} if self.stream else {}),     # else no token counts
            **({"reasoning_effort": self.reasoning_effort} if self.reasoning_effort is not None else {}),
            **({"response_format": {"type": "json_object"}} if json_mode else {}),
        }
        response = self._stream(payload) if self.stream else self._request("POST", "/chat/completions", payload)
        self.last_meta = {"finish_reason": (response.get("choices") or [{}])[0].get("finish_reason"),
                          "usage": response.get("usage"),
                          "model": response.get("model")}     # the ID the endpoint says it served
        if "reasoning_characters" in response:
            self.last_meta["reasoning_characters"] = response["reasoning_characters"]
        try:
            choice = response["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            detail = json.dumps(response, ensure_ascii=False)[:500].replace(self.api_key, "[REDACTED]")
            raise RuntimeError(f"Malformed chat completion response: {detail}") from error
        if not isinstance(content, str) or not content.strip():
            reason = choice.get("finish_reason")
            usage = response.get("usage") or {}
            if not isinstance(usage, dict):
                usage = {}
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            raise EmptyContentError(
                "Model returned no content"
                + (f" (finish_reason={reason})" if isinstance(reason, str) else "")
                + (f" (prompt_tokens={prompt_tokens})" if type(prompt_tokens) is int else "")
                + (f" (completion_tokens={completion_tokens})" if type(completion_tokens) is int else "")
            )
        return content

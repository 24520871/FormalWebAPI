"""Small OpenAI-compatible HTTP client, independent of the DeepSeek SDK."""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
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
        self.timeout = timeout
        self.stream = stream
        self.reasoning_effort = reasoning_effort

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
        response = self._request("POST", "/chat/completions", {
            "model": self.resolve_model(), "messages": messages, "temperature": self.temperature,
            "max_tokens": self.max_tokens, "stream": self.stream,
            **({"stream_options": {"include_usage": True}} if self.stream else {}),     # else no token counts
            **({"reasoning_effort": self.reasoning_effort} if self.reasoning_effort is not None else {}),
            **({"response_format": {"type": "json_object"}} if json_mode else {}),
        })
        self.last_meta = {"finish_reason": (response.get("choices") or [{}])[0].get("finish_reason"),
                          "usage": response.get("usage"),
                          "model": response.get("model")}     # the ID the endpoint says it served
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

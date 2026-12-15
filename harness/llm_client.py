"""Small OpenAI-compatible HTTP client, independent of the DeepSeek SDK."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path


class EmptyContentError(RuntimeError):
    """The provider returned no actionable text; retrying may help, but is bounded."""


class TransientModelError(RuntimeError):
    """The model request could not reach a healthy upstream; no tool action ran."""


class ChatClient:
    def __init__(self, base_url: str, model: str, api_key: str, *,
                 temperature: float = 0.1, max_tokens: int = 8192,
                 timeout: float = 120, reasoning_effort: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort
        self.last_completion: dict = {}
        self.last_meta: dict = {}

    def _request(self, method: str, suffix: str, payload: dict | None = None) -> dict:
        url = self.base_url + suffix
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": "curl/8.5.0"}
        request = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            # Some Cloudflare deployments challenge urllib even with identical
            # headers. curl is opt-in only for a Cloudflare 403 response.
            if error.code == 403 and error.headers.get("Server", "").lower().startswith("cloudflare") and shutil.which("curl"):
                error.close()
                return self._curl(method, url, body)
            with error:
                detail = error.read(500).decode("utf-8", errors="replace")
            kind = TransientModelError if error.code in {502, 503, 504} else RuntimeError
            raise kind(f"HTTP {error.code}: {detail.replace(self.api_key, '[REDACTED]')}") from None
        except urllib.error.URLError as error:
            reason = error.reason
            kind = (TransientModelError if isinstance(
                reason, (TimeoutError, ConnectionError, socket.gaierror)) else RuntimeError)
            raise kind(str(error).replace(self.api_key, "[REDACTED]")) from None
        except (OSError, ValueError) as error:
            kind = TransientModelError if isinstance(error, (TimeoutError, ConnectionError)) else RuntimeError
            raise kind(str(error).replace(self.api_key, "[REDACTED]")) from None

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
                'header = "Accept: application/json"',
                *([f"data-binary = {json.dumps('@' + str(path))}"] if path else []),
            ]) + "\n"
            result = subprocess.run(["curl", "--config", "-"], input=config,
                                    capture_output=True, text=True, timeout=self.timeout + 2)
            if result.returncode:
                kind = TransientModelError if result.returncode in {6, 7, 28} else RuntimeError
                raise kind(f"curl failed ({result.returncode}): "
                           + result.stderr[:500].replace(self.api_key, "[REDACTED]"))
            return json.loads(result.stdout)
        except subprocess.TimeoutExpired:
            raise TransientModelError("curl timed out while contacting the model") from None
        except (OSError, ValueError) as error:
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

    def complete(self, messages: list[dict], *, json_mode: bool = False) -> str:
        self.last_completion = {}
        self.last_meta = {}
        payload = {
            "model": self.resolve_model(), "messages": messages, "temperature": self.temperature,
            "max_tokens": self.max_tokens, "stream": False,
        }
        if self.reasoning_effort is not None:
            payload["reasoning_effort"] = self.reasoning_effort
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        response = self._request("POST", "/chat/completions", payload)
        try:
            choice = response["choices"][0]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise RuntimeError("Malformed chat completion response") from error
        usage = response.get("usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        self.last_meta = {
            "finish_reason": choice.get("finish_reason"),
            "usage": {name: usage.get(name) for name in ("prompt_tokens", "completion_tokens")
                      if type(usage.get(name)) is int},
        }
        self.last_completion = {
            "finish_reason": choice.get("finish_reason"),
            "prompt_tokens": usage.get("prompt_tokens") if type(usage.get("prompt_tokens")) is int else None,
            "completion_tokens": usage.get("completion_tokens") if type(usage.get("completion_tokens")) is int else None,
            "model_reported": response.get("model") if isinstance(response.get("model"), str) else None,
            # Store a length, not the private chain of thought.
            "reasoning_chars": len(choice["message"].get("reasoning"))
            if isinstance(choice["message"].get("reasoning"), str) else None,
        }
        if (self.model == "qwen3.5-9b" and self.last_completion["model_reported"] == "qwen3.5:9b-16k"
                and isinstance(self.last_completion["prompt_tokens"], int)
                and self.last_completion["prompt_tokens"] >= 16383):
            raise RuntimeError("Gateway truncated Qwen prompt at its observed 16k deployment limit; "
                               "reduce prompt/history before retrying.")
        if not isinstance(content, str) or not content.strip():
            reason = choice.get("finish_reason")
            prompt_tokens = usage.get("prompt_tokens")
            completion_tokens = usage.get("completion_tokens")
            raise EmptyContentError(
                "Model returned no content"
                + (f" (finish_reason={reason})" if isinstance(reason, str) else "")
                + (f" (prompt_tokens={prompt_tokens})" if type(prompt_tokens) is int else "")
                + (f" (completion_tokens={completion_tokens})" if type(completion_tokens) is int else "")
            )
        return content

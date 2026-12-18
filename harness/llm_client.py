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


class MalformedCompletionError(TransientModelError):
    """The gateway returned JSON, but not an OpenAI-compatible completion."""


SAFE_ERROR_CODES = frozenset({
    "upstream_unavailable", "upstream_error", "upstream_timeout", "origin_response_timeout",
    "rate_limit_exceeded", "insufficient_quota", "quota_exceeded", "model_not_found",
    "context_length_exceeded", "token_limit_exceeded", "invalid_request_error",
    "invalid_api_key", "authentication_error", "permission_denied",
    "service_unavailable", "internal_error", "server_error", "invalid_request",
    "model_overloaded", "overloaded_error",
})
SAFE_ERROR_TYPES = frozenset({
    "server_error", "invalid_request_error", "authentication_error",
    "permission_error", "rate_limit_error", "api_error", "overloaded_error",
})
AGX_MODEL = "qwen4-35b-a3b-agx"


def safe_error_shape(response: dict) -> str:
    """Report only numeric status and allowlisted machine codes, never provider text."""
    error = response.get("error")
    details = error if isinstance(error, dict) else {}
    parts = []
    for field in ("status", "status_code", "error_code"):
        status = details.get(field, response.get(field))
        if type(status) is int and 100 <= status <= 599:
            parts.append(f"status={status}")
            break
    for field, allowed, label in (("code", SAFE_ERROR_CODES, "error_code"),
                                  ("type", SAFE_ERROR_TYPES, "error_type")):
        value = details.get(field)
        if isinstance(value, str):
            parts.append(f"{label}={value if value in allowed else 'unrecognized'}")
    return ", " + ", ".join(parts) if parts else ""


def completion_shape(response: object) -> str:
    """Describe structure without logging response text, prompt, reasoning, or credentials."""
    if not isinstance(response, dict):
        return f"root={type(response).__name__}"
    choices = response.get("choices")
    if not isinstance(choices, list):
        kind = "missing" if "choices" not in response else type(choices).__name__
    elif not choices:
        kind = "empty"
    elif not isinstance(choices[0], dict):
        kind = "non-object choice"
    else:
        message = choices[0].get("message")
        if not isinstance(message, dict):
            kind = "missing message"
        else:
            kind = "missing content" if "content" not in message else "content present"
    return (f"choices={kind}, error_present={isinstance(response.get('error'), dict)}"
            + safe_error_shape(response))


def consume_sse(lines) -> tuple[str, dict]:
    """Read OpenAI SSE deltas; never accept partial code without a [DONE] marker."""
    parts: list[str] = []
    finish_reason = None
    usage: dict = {}
    model_reported = None
    for raw in lines:
        line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        line = line.rstrip("\r\n")
        if not line.startswith("data:"):
            # Some gateways return a JSON error envelope with HTTP 200 instead of SSE.
            if line.startswith("{"):
                try:
                    envelope = json.loads(line)
                except ValueError:
                    continue
                if isinstance(envelope, dict) and "error" in envelope:
                    raise MalformedCompletionError(
                        f"Malformed streaming response ({completion_shape(envelope)})")
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            if finish_reason == "length":
                raise EmptyContentError("Model output truncated (finish_reason=length)")
            content = "".join(parts)
            if not content.strip():
                raise EmptyContentError("Model returned no content in completed stream")
            return content, {
                "finish_reason": finish_reason,
                "usage": {name: usage[name] for name in ("prompt_tokens", "completion_tokens")
                          if type(usage.get(name)) is int},
                "model_reported": model_reported,
            }
        try:
            event = json.loads(data)
        except ValueError:
            raise MalformedCompletionError("Malformed SSE event (invalid JSON)") from None
        if not isinstance(event, dict):
            raise MalformedCompletionError("Malformed SSE event (not an object)")
        if "error" in event:
            raise MalformedCompletionError(f"Streaming gateway error ({completion_shape(event)})")
        if isinstance(event.get("usage"), dict):
            usage = event["usage"]
        if isinstance(event.get("model"), str):
            model_reported = event["model"]
        choices = event.get("choices")
        if not isinstance(choices, list):
            raise MalformedCompletionError(f"Malformed SSE event ({completion_shape(event)})")
        for choice in choices:
            if not isinstance(choice, dict):
                raise MalformedCompletionError("Malformed SSE event (non-object choice)")
            delta = choice.get("delta")
            if delta is not None and not isinstance(delta, dict):
                raise MalformedCompletionError("Malformed SSE event (non-object delta)")
            fragment = (delta or {}).get("content")
            if fragment is not None and not isinstance(fragment, str):
                raise MalformedCompletionError("Malformed SSE event (non-text content)")
            if fragment:
                parts.append(fragment)
            finish_reason = choice.get("finish_reason") or finish_reason
    raise TransientModelError("Stream ended before [DONE]; partial output discarded")


class ChatClient:
    def __init__(self, base_url: str, model: str, api_key: str, *,
                  temperature: float = 0.1, max_tokens: int = 8192,
                  timeout: float = 120, reasoning_effort: str | None = None,
                  stream: bool | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort
        # AGX must be called with stream=true; explicit False is still honored for tests/callers.
        self._auto_stream = stream is None
        self.stream = (model == AGX_MODEL) if stream is None else stream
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

    def _stream_request(self, payload: dict) -> tuple[str, dict]:
        url = self.base_url + "/chat/completions"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json", "Accept": "text/event-stream",
                     "User-Agent": "curl/8.5.0"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                if "application/json" in response.headers.get("Content-Type", "").lower():
                    try:
                        envelope = json.loads(response.read())
                    except ValueError:
                        raise MalformedCompletionError("Malformed streaming response (invalid JSON)") from None
                    raise MalformedCompletionError(
                        f"Malformed streaming response ({completion_shape(envelope)})")
                return consume_sse(response)
        except urllib.error.HTTPError as error:
            if (error.code == 403 and error.headers.get("Server", "").lower().startswith("cloudflare")
                    and shutil.which("curl")):
                error.close()
                return self._curl_stream(url, body)
            with error:
                try:
                    detail = json.loads(error.read(500))
                except (ValueError, UnicodeDecodeError):
                    detail = None
            kind = TransientModelError if error.code in {502, 503, 504, 524} else RuntimeError
            raise kind(f"HTTP {error.code}" + (safe_error_shape(detail) if isinstance(detail, dict) else "")) from None
        except urllib.error.URLError as error:
            raise TransientModelError(f"Streaming connection failure ({type(error.reason).__name__})") from None
        except (TimeoutError, ConnectionError) as error:
            raise TransientModelError(f"Streaming connection failure ({type(error).__name__})") from None

    def _curl_stream(self, url: str, body: bytes) -> tuple[str, dict]:
        """Incremental Cloudflare-403 fallback; credentials go through stdin, not argv."""
        with tempfile.NamedTemporaryFile(prefix="translate-stream-", delete=False) as data:
            path = Path(data.name)
            os.chmod(path, 0o600)
            data.write(body)
        try:
            config = "\n".join([
                "silent", "show-error", "fail-with-body", "no-buffer",
                "connect-timeout = 10",
                f"max-time = {max(1, int(self.timeout))}",
                'request = "POST"',
                f"url = {json.dumps(url)}",
                f"header = {json.dumps('Authorization: Bearer ' + self.api_key)}",
                'header = "Content-Type: application/json"',
                'header = "Accept: text/event-stream"',
                f"data-binary = {json.dumps('@' + str(path))}",
            ]) + "\n"
            process = subprocess.Popen(["curl", "--config", "-"], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                assert process.stdin is not None and process.stdout is not None
                process.stdin.write(config.encode("utf-8"))
                process.stdin.close()
                content = consume_sse(process.stdout)
                # [DONE] is the successful boundary; do not wait for an idle connection.
                return content
            finally:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
                if process.stdout:
                    process.stdout.close()
                if process.stderr:
                    process.stderr.close()
        finally:
            path.unlink(missing_ok=True)

    def resolve_model(self) -> str:
        if self.model:
            return self.model
        models = self._request("GET", "/models").get("data", [])
        ids = [item["id"] for item in models if isinstance(item, dict) and isinstance(item.get("id"), str)]
        if len(ids) != 1:
            raise ValueError(f"Specify a model ID; /models returned {len(ids)} choices")
        self.model = ids[0]
        if self._auto_stream and self.model == AGX_MODEL:
            self.stream = True
        return self.model

    def complete(self, messages: list[dict], *, json_mode: bool = False) -> str:
        # An HTTP failure must not inherit usage/model metadata from a prior turn.
        self.last_completion = {}
        self.last_meta = {}
        payload = {
            "model": self.resolve_model(), "messages": messages, "temperature": self.temperature,
            "max_tokens": self.max_tokens, "stream": self.stream,
        }
        if self.reasoning_effort is not None:
            payload["reasoning_effort"] = self.reasoning_effort
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if self.stream:
            content, metadata = self._stream_request(payload)
            self.last_meta = {"finish_reason": metadata["finish_reason"], "usage": metadata["usage"]}
            self.last_completion = {
                "finish_reason": metadata["finish_reason"],
                "prompt_tokens": metadata["usage"].get("prompt_tokens"),
                "completion_tokens": metadata["usage"].get("completion_tokens"),
                "model_reported": metadata["model_reported"],
                "reasoning_chars": None,
            }
            return content
        response = self._request("POST", "/chat/completions", payload)
        if (not isinstance(response, dict) or not isinstance(response.get("choices"), list)
                or not response["choices"] or not isinstance(response["choices"][0], dict)
                or not isinstance(response["choices"][0].get("message"), dict)
                or "content" not in response["choices"][0]["message"]):
            raise MalformedCompletionError(
                f"Malformed chat completion response ({completion_shape(response)})")
        choice = response["choices"][0]
        content = choice["message"]["content"]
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

"""Bounded host-only model connections; no retries or fallback models."""
from __future__ import annotations

import os
import socket
import time
from typing import Annotated, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import Field, ValidationError

from harness.interfaces import Endpoint
from harness.chat import collect_completion, sse_data
from harness.progress import emit

from ..config import ModelOptions, NvidiaOptions, OpenAICompatibleOptions
from ..schemas import NonnegativeInt, Record, Versioned
from ..serialization import canonical_bytes, parse_json


class Message(Record):
    role: Annotated[str, Field(pattern=r"^(system|user|assistant)$")]
    content: Annotated[str, Field(min_length=1, max_length=262144)]


class TokenUsage(Record):
    input_tokens: NonnegativeInt
    output_tokens: NonnegativeInt
    reasoning_tokens: NonnegativeInt | None = None


class Completion(Versioned):
    request_id: str
    requested_model: str
    reported_model: str
    provider: str | None
    content: str
    finish_reason: str
    usage: TokenUsage | None
    # Model reasoning text is deliberately excluded from this public record.


class ProviderError(RuntimeError):
    def __init__(self, code: str, *, http_status: int | None = None):
        super().__init__(code)
        self.code, self.http_status = code, http_status


class LLMProvider(Protocol):
    def complete(self, messages: tuple[Message, ...], *, max_output_tokens: int, timeout_s: float) -> Completion: ...


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderError("REDIRECT_REJECTED", http_status=code)


class OpenRouterProvider:
    def __init__(self, endpoint: Endpoint, options: ModelOptions):
        if endpoint.base_url.rstrip("/") != "https://openrouter.ai/api/v1":
            raise ValueError("OpenRouter provider requires the explicitly authorized OpenRouter URL")
        if endpoint.reasoning_effort is not None:
            raise ValueError("use SRCFA model_options.reasoning_enabled rather than conflicting reasoning_effort")
        self.endpoint, self.options = endpoint, options

    def payload(self, messages, max_output_tokens):
        return {"model": self.endpoint.model, "messages": [m.model_dump() for m in messages],
                "reasoning": {"enabled": self.options.reasoning_enabled},
                "provider": {"allow_fallbacks": False, "require_parameters": True},
                "temperature": self.options.temperature, "max_tokens": max_output_tokens, "stream": False}

    def read_response(self, response, key, deadline):
        if response.headers.get_content_type() != "application/json":
            raise ProviderError("INVALID_CONTENT_TYPE")
        raw = response.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ProviderError("RESPONSE_TOO_LARGE")
        if key in raw.decode("utf-8"):
            raise ProviderError("CREDENTIAL_ECHO_REJECTED")
        return parse_json(raw)

    def allowed_models(self):
        return (self.endpoint.model, self.endpoint.model.removesuffix(":free"))

    def complete(self, messages: tuple[Message, ...], *, max_output_tokens: int, timeout_s: float) -> Completion:
        if type(max_output_tokens) is not int or max_output_tokens <= 0 or timeout_s <= 0:
            raise ValueError("invalid provider limits")
        if not messages or len(messages) > 128 or not all(isinstance(m, Message) for m in messages):
            raise ValueError("invalid provider messages")
        key = os.environ.get(self.endpoint.api_key_env)
        if not key:
            raise ProviderError("MISSING_CREDENTIAL")
        payload = self.payload(messages, max_output_tokens)
        body = canonical_bytes(payload)
        if len(body) > 1_048_576:
            raise ProviderError("REQUEST_TOO_LARGE")
        request = Request(self.endpoint.base_url.rstrip("/") + "/chat/completions", data=body,
                          headers={"Content-Type": "application/json", "Authorization": "Bearer " + key,
                                   "Accept": "text/event-stream" if payload["stream"] else "application/json",
                                   "User-Agent": "FormalWebAPI-SRCFA/0.1"})
        deadline = time.monotonic() + timeout_s
        try:
            with build_opener(NoRedirect()).open(request, timeout=timeout_s) as response:
                emit("srcfa_llm_connected", http_status=response.status, streaming=payload["stream"])
                if response.status != 200:
                    raise ProviderError("HTTP_ERROR", http_status=response.status)
                data = self.read_response(response, key, deadline)
            if not isinstance(data, dict) or data.get("error"):
                raise ProviderError("PROVIDER_ERROR")
            choices = data.get("choices")
            if not isinstance(choices, list) or len(choices) != 1:
                raise ProviderError("INVALID_CHOICES")
            choice = choices[0]
            message = choice["message"]
            content = message.get("content")
            reported = data.get("model")
            # OpenRouter may return the underlying model ID without its :free variant.
            if reported not in self.allowed_models():
                raise ProviderError("MODEL_MISMATCH")
            if choice.get("finish_reason") != "stop":
                raise ProviderError("INCOMPLETE_COMPLETION")
            if not isinstance(content, str) or not content.strip() or message.get("tool_calls"):
                raise ProviderError("INVALID_ASSISTANT_CONTENT")
            # Check decoded strings too: JSON escapes must not hide an echo.
            if key in canonical_bytes(data).decode("utf-8"):
                raise ProviderError("CREDENTIAL_ECHO_REJECTED")
            usage = None
            if data.get("usage") is not None:
                actual = data["usage"]
                reasoning = actual.get("completion_tokens_details") or {}
                usage = TokenUsage(input_tokens=actual["prompt_tokens"], output_tokens=actual["completion_tokens"],
                                   reasoning_tokens=reasoning.get("reasoning_tokens"))
                if usage.output_tokens > max_output_tokens:
                    raise ProviderError("OUTPUT_BUDGET_VIOLATION")
            return Completion(schema_version=1, request_id=data["id"], requested_model=self.endpoint.model,
                              reported_model=reported, provider=data.get("provider"), content=content,
                              finish_reason=choice["finish_reason"], usage=usage)
        except ProviderError:
            raise
        except HTTPError as error:
            # Error bodies can contain credentials or prompt data; do not retain them.
            error.close()
            raise ProviderError("HTTP_ERROR", http_status=error.code) from None
        except (TimeoutError, socket.timeout):
            raise ProviderError("TIMEOUT") from None
        except URLError:
            raise ProviderError("NETWORK_ERROR") from None
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, ValidationError):
            raise ProviderError("PROTOCOL_ERROR") from None


class NvidiaProvider(OpenRouterProvider):
    def __init__(self, endpoint: Endpoint, options: NvidiaOptions):
        if endpoint.base_url.rstrip("/") != "https://integrate.api.nvidia.com/v1":
            raise ValueError("NVIDIA provider requires the explicitly authorized NVIDIA URL")
        if endpoint.reasoning_effort not in (None, options.reasoning_effort):
            raise ValueError("conflicting NVIDIA reasoning_effort settings")
        self.endpoint, self.options = endpoint, options

    def allowed_models(self):
        return (self.endpoint.model,)

    def response_byte_limit(self):
        return 1_048_576

    def payload(self, messages, max_output_tokens):
        options = self.options.model_dump(exclude={"provider"})
        return {"model": self.endpoint.model, "messages": [m.model_dump() for m in messages],
                "max_tokens": max_output_tokens, "stream_options": {"include_usage": True}, **options}

    def read_response(self, response, key, deadline):
        if response.headers.get_content_type() != "text/event-stream":
            raise ProviderError("INVALID_CONTENT_TYPE")
        byte_limit = self.response_byte_limit()
        total, done = 0, False
        chunks = reasoning_chars = content_chars = 0
        last_emit, last_phase = 0.0, ""

        def lines():
            nonlocal total, done
            while True:
                if time.monotonic() >= deadline:
                    raise ProviderError("TIMEOUT")
                raw = response.readline(byte_limit + 1 - total)
                total += len(raw)
                if total > byte_limit:
                    raise ProviderError("RESPONSE_TOO_LARGE")
                if not raw:
                    break
                line = raw.decode("utf-8-sig" if total == len(raw) else "utf-8")
                if key in line:
                    raise ProviderError("CREDENTIAL_ECHO_REJECTED")
                yield line

        def validated_events():
            nonlocal done, chunks, reasoning_chars, content_chars, last_emit, last_phase
            for value in sse_data(lines()):
                if value == "[DONE]":
                    done = True
                else:
                    chunk = parse_json(value)
                    if not isinstance(chunk, dict) or chunk.get("error"):
                        raise ProviderError("PROVIDER_ERROR")
                    if key in canonical_bytes(chunk).decode("utf-8"):
                        raise ProviderError("CREDENTIAL_ECHO_REJECTED")
                    if chunk.get("model", self.endpoint.model) not in self.allowed_models():
                        raise ProviderError("MODEL_MISMATCH")
                    choices = chunk.get("choices", [])
                    if not isinstance(choices, list) or len(choices) > 1 or any(c.get("index", 0) != 0 for c in choices):
                        raise ProviderError("INVALID_CHOICES")
                    chunks += 1
                    phase = "receiving"
                    for choice in choices:
                        delta = choice.get("delta") or {}
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                        content = delta.get("content")
                        if isinstance(reasoning, str) and reasoning:
                            reasoning_chars += len(reasoning)
                            phase = "reasoning"
                        if isinstance(content, str) and content:
                            content_chars += len(content)
                            phase = "content"
                    now = time.monotonic()
                    if phase != last_phase or now - last_emit >= 1 or chunk.get("usage") is not None:
                        emit("srcfa_llm_stream", phase=phase, chunks=chunks, bytes=total,
                             reasoning_chars=reasoning_chars, content_chars=content_chars)
                        last_emit, last_phase = now, phase
                # Reframe validated multiline events for the shared assembler.
                for part in value.split("\n"):
                    yield "data: " + part + "\n"
                yield "\n"

        result = collect_completion(validated_events())
        if not done:
            raise ProviderError("INCOMPLETE_COMPLETION")
        if time.monotonic() >= deadline:
            raise ProviderError("TIMEOUT")
        return result


class OpenAICompatibleProvider(NvidiaProvider):
    """Use the explicitly configured harness endpoint with standard chat parameters."""

    def __init__(self, endpoint: Endpoint, options: OpenAICompatibleOptions):
        self.endpoint, self.options = endpoint, options

    def allowed_models(self):
        if self.options.response_model is not None:
            return (self.endpoint.model, self.options.response_model)
        return (self.endpoint.model,)

    def response_byte_limit(self):
        return self.options.max_response_bytes

    def payload(self, messages, max_output_tokens):
        payload = {
            "model": self.endpoint.model,
            "messages": [m.model_dump() for m in messages],
            "max_tokens": max_output_tokens,
            "temperature": self.options.temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if self.endpoint.reasoning_effort is not None:
            payload["reasoning_effort"] = self.endpoint.reasoning_effort
        if self.options.top_p is not None:
            payload["top_p"] = self.options.top_p
        template = {name: value for name in ("enable_thinking", "medium_effort", "force_nonempty_content")
                    if (value := getattr(self.options, name)) is not None}
        if template:
            payload["chat_template_kwargs"] = template
        return payload


def build_provider(endpoint: Endpoint, options: ModelOptions | NvidiaOptions | OpenAICompatibleOptions) -> LLMProvider:
    if isinstance(options, OpenAICompatibleOptions):
        return OpenAICompatibleProvider(endpoint, options)
    if isinstance(options, NvidiaOptions):
        return NvidiaProvider(endpoint, options)
    return OpenRouterProvider(endpoint, options)

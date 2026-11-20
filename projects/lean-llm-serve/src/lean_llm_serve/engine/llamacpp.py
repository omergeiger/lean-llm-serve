"""LlamaCppEngine: adapter for llama.cpp `llama-server` (OpenAI-compatible API) over httpx (ADR-0001).

- Always streams upstream (a single code path; `chat` just joins the stream).
- Endpoint and bearer key are bound per wake (`bind` / `unbind`); the key lives in memory only (N2).
  Unbound means the engine host is asleep: every call fails with `model_warming`.
- No redirects, bounded line and stream sizes, strict parsing of every upstream frame.
- Never logs or echoes prompts, completions or upstream error bodies.

Upstream contract used (llama.cpp server; field names recorded in docs/build-plan.md step 6 notes):
  POST /v1/chat/completions  stream=true, stream_options.include_usage, response_format json_schema
  POST /tokenize             {"content": str} -> {"tokens": [...]}
  GET  /health               200 when the model is loaded, 503 while loading
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import AsyncIterator, Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

from ..clock import Clock, RealClock
from ..errors import ApiError
from .base import ChatRequest, Completion, Delta, Usage

log = logging.getLogger("lean_llm_serve.engine")

MAX_LINE_BYTES = 256 * 1024  # one SSE line
MAX_STREAM_BYTES = 8 * 1024 * 1024  # one whole upstream response
MAX_JSON_BYTES = 1024 * 1024  # /tokenize and /health bodies
TEMPLATE_TOKENS_PER_MESSAGE = 4  # chat-template overhead added to the /tokenize count (an upper-ish estimate)
UPSTREAM_BUSY_RETRY_S = 30
UPSTREAM_LOST_RETRY_S = 60


def estimate_tokens(messages: list[dict[str, Any]]) -> int:
    """UTF-8 bytes/3 estimate, used while the engine host is asleep (never wakes anything).

    Bytes, not characters: a token is at least one byte, so CJK or emoji text (about one token per
    character, 3-4 bytes each) is not under-counted three-fold against the input limit (FR-7).
    """
    return math.ceil(sum(len(str(m.get("content", "")).encode("utf-8")) for m in messages) / 3)


def _bad_upstream() -> ApiError:
    return ApiError("internal_error", "engine returned an invalid response")


class LlamaCppEngine:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        clock: Clock | None = None,
        client: httpx.AsyncClient | None = None,
        on_lost: Callable[[], None] | None = None,
    ) -> None:
        self.clock = clock or RealClock()
        self.on_lost = on_lost  # called when the connection to a bound engine fails (host may be gone)
        self._client = client
        self._url: str | None = None
        self._key: str | None = None
        if base_url is not None:
            self.bind(base_url, api_key or "")

    # -- per-wake binding --------------------------------------------------------------

    def bind(self, base_url: str, api_key: str) -> None:
        parts = urlsplit(base_url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            raise ValueError("engine URL must be http(s) with a host and no credentials")
        self._url = base_url.rstrip("/")
        self._key = api_key

    def unbind(self) -> None:
        self._url = self._key = None

    @property
    def bound(self) -> bool:
        return self._url is not None

    def _endpoint(self) -> tuple[str, dict[str, str]]:
        if self._url is None:
            raise ApiError("model_warming", "engine is not running", retry_after_s=UPSTREAM_LOST_RETRY_S)
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        return self._url, headers

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(follow_redirects=False, trust_env=False)
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    # -- plumbing ----------------------------------------------------------------------

    def _timeout(self, deadline: float | None) -> httpx.Timeout:
        if deadline is None:
            return httpx.Timeout(120.0, connect=10.0)
        remaining = deadline - self.clock.now()
        if remaining <= 0:
            raise ApiError("generation_timeout", "generation timed out")
        return httpx.Timeout(remaining, connect=min(10.0, remaining))

    def _lost(self) -> ApiError:
        if self.on_lost is not None:
            self.on_lost()
        return ApiError("model_warming", "engine connection lost", retry_after_s=UPSTREAM_LOST_RETRY_S)

    @staticmethod
    def _status_error(status: int) -> ApiError:
        # The upstream body is never read or echoed.
        if status in (429, 502, 503, 504):
            return ApiError("model_warming", "engine is busy or loading", retry_after_s=UPSTREAM_BUSY_RETRY_S)
        if status == 400:
            return ApiError("invalid_request", "engine rejected the request (check input size)")
        if status in (401, 403):
            log.error("engine_auth_failed status=%s", status)
        return ApiError("internal_error", "engine error")

    async def _bounded_json(self, method: str, path: str, body: Any, deadline: float | None) -> Any:
        url, headers = self._endpoint()
        try:
            async with self._http().stream(
                method, url + path, json=body, headers=headers, timeout=self._timeout(deadline)
            ) as resp:
                if resp.status_code != 200:
                    raise self._status_error(resp.status_code)
                data = b""
                async for part in resp.aiter_bytes():
                    data += part
                    if len(data) > MAX_JSON_BYTES:
                        raise _bad_upstream()
        except httpx.ConnectTimeout:
            raise self._lost() from None
        except httpx.TimeoutException:
            raise ApiError("generation_timeout", "generation timed out") from None
        except httpx.TransportError:
            raise self._lost() from None
        try:
            return json.loads(data)
        except ValueError:
            raise _bad_upstream() from None

    async def _lines(self, resp: httpx.Response) -> AsyncIterator[bytes]:
        buf, total = b"", 0
        async for part in resp.aiter_bytes():
            total += len(part)
            if total > MAX_STREAM_BYTES:
                raise _bad_upstream()
            buf += part
            *lines, buf = buf.split(b"\n")
            for line in lines:
                yield line.rstrip(b"\r")
            if len(buf) > MAX_LINE_BYTES:
                raise _bad_upstream()
        if buf.strip():
            yield buf

    # -- Engine interface --------------------------------------------------------------

    async def health(self) -> bool:
        try:
            url, headers = self._endpoint()
            # Streamed and never read: the endpoint is untrusted input, so no body is buffered.
            async with self._http().stream("GET", url + "/health", headers=headers, timeout=10.0) as resp:
                return resp.status_code == 200
        except (ApiError, httpx.HTTPError):
            return False

    async def tokenize(self, messages: list[dict[str, Any]]) -> int:
        text = "\n".join(f"{m.get('role', '')}: {m.get('content', '')}" for m in messages)
        data = await self._bounded_json("POST", "/tokenize", {"content": text}, None)
        tokens = data.get("tokens") if isinstance(data, dict) else None
        if not isinstance(tokens, list):
            raise _bad_upstream()
        return len(tokens) + TEMPLATE_TOKENS_PER_MESSAGE * len(messages)

    @staticmethod
    def _body(req: ChatRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": req.model,
            "messages": req.messages,
            "max_tokens": req.max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        for name in ("temperature", "top_p", "stop", "seed"):
            value = getattr(req, name)
            if value is not None:
                body[name] = value
        if req.json_schema is not None:
            body["response_format"] = {"type": "json_schema", "json_schema": {"schema": req.json_schema}}
        return body

    async def chat_stream(self, req: ChatRequest, deadline: float | None) -> AsyncIterator[Delta]:
        url, headers = self._endpoint()
        timeout = self._timeout(deadline)
        finish: str | None = None
        usage: Usage | None = None
        pieces = 0
        done = False
        try:
            async with self._http().stream(
                "POST", url + "/v1/chat/completions", json=self._body(req), headers=headers, timeout=timeout
            ) as resp:
                if resp.status_code != 200:
                    raise self._status_error(resp.status_code)
                async for raw in self._lines(resp):
                    if deadline is not None and self.clock.now() > deadline:
                        raise ApiError("generation_timeout", "generation timed out")
                    if not raw.startswith(b"data:"):
                        continue  # blank separators, comments and other SSE fields
                    payload = raw[5:].strip()
                    if payload == b"[DONE]":
                        done = True
                        break
                    text, fin, use = self._parse_chunk(payload)
                    finish = fin or finish
                    usage = use or usage
                    if text:
                        pieces += 1
                        yield Delta(text=text)
        except httpx.ConnectTimeout:
            raise self._lost() from None
        except httpx.TimeoutException:
            raise ApiError("generation_timeout", "generation timed out") from None
        except httpx.TransportError:
            raise self._lost() from None
        if not done and finish is None:
            raise self._lost()  # stream ended with no terminator: the host went away
        if usage is None:  # the server sent no usage: count what we saw
            try:
                prompt = await self.tokenize(req.messages)
            except ApiError:
                prompt = estimate_tokens(req.messages)
            usage = Usage(prompt, pieces)
        yield Delta(finish_reason=finish if finish in ("stop", "length") else "stop", usage=usage)

    @staticmethod
    def _parse_chunk(payload: bytes) -> tuple[str, str | None, Usage | None]:
        try:
            obj = json.loads(payload)
        except ValueError:
            raise _bad_upstream() from None
        if not isinstance(obj, dict):
            raise _bad_upstream()
        if "error" in obj:
            raise ApiError("internal_error", "engine error")
        choices = obj.get("choices")
        if not isinstance(choices, list):
            raise _bad_upstream()
        text, finish = "", None
        if choices:
            choice = choices[0]
            delta = choice.get("delta") if isinstance(choice, dict) else None
            if not isinstance(delta, dict):
                raise _bad_upstream()
            content = delta.get("content")
            if content is not None and not isinstance(content, str):
                raise _bad_upstream()
            text = content or ""
            fin = choice.get("finish_reason")
            if fin is not None and not isinstance(fin, str):
                raise _bad_upstream()
            finish = fin
        usage = None
        raw_usage = obj.get("usage")
        if raw_usage is not None:
            p = raw_usage.get("prompt_tokens") if isinstance(raw_usage, dict) else None
            c = raw_usage.get("completion_tokens") if isinstance(raw_usage, dict) else None
            if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (p, c)):
                raise _bad_upstream()
            usage = Usage(p, c)
        return text, finish, usage

    async def chat(self, req: ChatRequest, deadline: float | None) -> Completion:
        text, finish, usage = "", "stop", Usage(0, 0)
        async for d in self.chat_stream(req, deadline):
            text += d.text
            if d.finish_reason:
                finish, usage = d.finish_reason, d.usage or usage
        return Completion(text=text, finish_reason=finish, usage=usage)


__all__ = ["LlamaCppEngine", "estimate_tokens"]

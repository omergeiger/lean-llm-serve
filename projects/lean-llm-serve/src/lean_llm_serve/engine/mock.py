"""MockEngine: deterministic, GPU-free engine for tests and local runs (FR-29).

Output length derives from the length of the last user message, never from its
content, so nothing a caller sent is echoed or logged. Token count = whitespace split.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

from ..clock import Clock, RealClock
from ..errors import ApiError
from .base import ChatRequest, Completion, Delta, Usage

_WORDS = ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel")
FAILURE_KINDS = ("timeout", "error", "disconnect")


class MockEngine:
    def __init__(
        self,
        *,
        clock: Clock | None = None,
        tokens_per_s: float = 0.0,
        first_token_delay_s: float = 0.0,
        fail: str | None = None,
        fail_after_tokens: int = 0,
        reply: str | None = None,
    ) -> None:
        self.clock = clock or RealClock()
        self.tokens_per_s = tokens_per_s
        self.first_token_delay_s = first_token_delay_s
        # Failure injection: `fail` is raised after `fail_after_tokens` tokens were produced.
        self.fail = fail
        self.fail_after_tokens = fail_after_tokens
        self.reply = reply  # fixed output (one token per whitespace-separated word), e.g. JSON for schema tests
        self.calls = 0
        self.endpoint: tuple[str, str] | None = None  # (url, key) when a HostController bound it

    # -- helpers -----------------------------------------------------------------------

    @staticmethod
    def _last_user_len(messages: list[dict[str, Any]]) -> int:
        for m in reversed(messages):
            if m.get("role") == "user":
                return len(str(m.get("content", "")))
        return 0

    def _planned_words(self, req: ChatRequest) -> tuple[list[str], str]:
        if self.reply is not None:
            words = re.findall(r"\s*\S+", self.reply)
        else:
            n = 5 + self._last_user_len(req.messages) % 20
            words = [_WORDS[i % len(_WORDS)] for i in range(n)]
        n = len(words)
        if n > req.max_tokens:
            return words[: req.max_tokens], "length"
        return words, "stop"

    async def tokenize(self, messages: list[dict[str, Any]]) -> int:
        return sum(len(str(m.get("content", "")).split()) for m in messages)

    def bind(self, base_url: str, api_key: str) -> None:
        self.endpoint = (base_url, api_key)

    def unbind(self) -> None:
        self.endpoint = None

    async def health(self) -> bool:
        return True

    def _raise_failure(self) -> None:
        if self.fail == "timeout":
            raise ApiError("generation_timeout", "generation timed out")
        if self.fail == "disconnect":
            raise ApiError("model_warming", "engine connection lost", retry_after_s=60)
        raise ApiError("internal_error", "engine error")

    async def _pause(self, seconds: float, deadline: float | None) -> None:
        if seconds <= 0:
            return
        if deadline is not None and self.clock.now() + seconds > deadline:
            await self.clock.sleep(max(deadline - self.clock.now(), 0))
            raise ApiError("generation_timeout", "generation timed out")
        await self.clock.sleep(seconds)

    # -- Engine interface --------------------------------------------------------------

    async def chat_stream(self, req: ChatRequest, deadline: float | None) -> AsyncIterator[Delta]:
        self.calls += 1
        words, finish = self._planned_words(req)
        prompt_tokens = await self.tokenize(req.messages)
        await self._pause(self.first_token_delay_s, deadline)
        per_token = 1.0 / self.tokens_per_s if self.tokens_per_s > 0 else 0.0
        for i, word in enumerate(words):
            if self.fail and i == self.fail_after_tokens:
                self._raise_failure()
            if i > 0:
                await self._pause(per_token, deadline)
            yield Delta(text=word if i == 0 or self.reply is not None else " " + word)
        if self.fail and self.fail_after_tokens >= len(words):
            self._raise_failure()
        yield Delta(finish_reason=finish, usage=Usage(prompt_tokens, len(words)))

    async def chat(self, req: ChatRequest, deadline: float | None) -> Completion:
        text, finish, usage = "", "stop", Usage(0, 0)
        async for d in self.chat_stream(req, deadline):
            text += d.text
            if d.finish_reason:
                finish, usage = d.finish_reason, d.usage or usage
        return Completion(text=text, finish_reason=finish, usage=usage)

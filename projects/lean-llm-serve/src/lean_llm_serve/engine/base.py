"""Engine interface (ADR-0001 seam). Adapters know one inference server; the core knows none.

`deadline` is an absolute time on the injected Clock; an engine that runs past it
raises ApiError("generation_timeout"). Cancellation is plain asyncio task cancel.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ChatRequest:
    model: str
    messages: list[dict[str, Any]]
    max_tokens: int
    temperature: float | None = None
    top_p: float | None = None
    stop: list[str] | None = None
    seed: int | None = None
    json_schema: dict[str, Any] | None = None  # structured output; the adapter may constrain decoding with it


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int
    completion_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True)
class Completion:
    text: str
    finish_reason: str  # "stop" or "length"
    usage: Usage


@dataclass(frozen=True)
class Delta:
    """One streamed piece. The last Delta of a stream carries finish_reason and usage."""

    text: str = ""
    finish_reason: str | None = None
    usage: Usage | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class Engine(Protocol):
    async def chat(self, req: ChatRequest, deadline: float | None) -> Completion: ...

    def chat_stream(self, req: ChatRequest, deadline: float | None) -> AsyncIterator[Delta]: ...

    async def tokenize(self, messages: list[dict[str, Any]]) -> int: ...

    async def health(self) -> bool: ...

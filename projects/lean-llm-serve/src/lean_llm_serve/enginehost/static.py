"""StaticHost: no-op host for an engine that is always on (mock engine, or ENGINE_HOST=static).

Same surface the app and scheduler use on HostController, with nothing to wake or terminate.
"""

from __future__ import annotations

from typing import Any


class StaticHost:
    state = "ready"
    ready = True

    def __init__(self, engine: Any) -> None:
        self.engine = engine

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "uptime_s": 0, "idle_s": 0}

    async def count_tokens(self, messages: list[dict[str, Any]]) -> int:
        return await self.engine.tokenize(messages)

    async def admit(self, tier: str, max_wait_s: float, key_id: str | None = None) -> None:
        return None

    def touch(self, tier: str = "P0") -> None:
        return None

    def host_lost(self) -> None:
        return None

    budget: Any = None  # nothing to wake or cap; the chat path still checks the budget stage

    def cap_reached(self) -> None:
        return None

    def wake(self) -> None:
        return None

    async def sleep(self, reason: str = "cli") -> None:
        return None

    async def reconcile(self) -> int:
        return 0

    async def close(self) -> None:
        return None

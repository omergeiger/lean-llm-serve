"""EngineHost interface: the only place a provider API is known (design section 2, ADR-0001).

The core (controller, scheduler, API) imports nothing provider specific. An adapter turns four
calls into provider requests. Arguments to `create` come from configuration only, never from a
request (S19). `terminate` must be idempotent: terminating a missing host is not an error.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

HostState = Literal["starting", "running", "gone"]
HostErrorKind = Literal["no_capacity", "insufficient_balance", "unauthorized", "error"]


class HostError(Exception):
    """A failed provider call. `kind` is all the core branches on; the message never carries secrets."""

    def __init__(self, kind: HostErrorKind, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


@dataclass(frozen=True)
class HostInstance:
    host_id: str
    name: str
    state: HostState
    url: str | None = None  # engine base URL once running
    rate_usd_h: float | None = None  # provider-reported hourly rate, when known


class EngineHost(Protocol):
    async def create(self, name: str, engine_key: str) -> HostInstance:
        """Start a host named `name` whose llama-server requires `engine_key`. May raise HostError."""

    async def status(self, host_id: str) -> HostInstance:
        """Current state; a missing host is reported as state 'gone', not raised."""

    async def terminate(self, host_id: str) -> None:
        """Idempotent. Terminating a host that is already gone succeeds."""

    async def list_named(self, prefix: str) -> list[HostInstance]:
        """Hosts whose name starts with `prefix` (used to adopt or reap after ambiguous creates)."""

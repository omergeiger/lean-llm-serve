"""Two-level in-process scheduler (ADR-0002 option B).

- P0: FIFO, may use every slot.
- P1: starts only when no P0 is queued and a P1-eligible slot is free
  (running P1 < P1_MAX_SLOTS, so one slot stays free for P0); picks the oldest
  waiting request whose key has none running (FIFO = aging, per-key cap = fairness).
- Never preempts a running request (FR-18). Never promotes P1 ahead of P0.
- Host state: with a `gate` (HostController) every request first passes `gate.admit(tier, p0_max_wait_s)`,
  which wakes a sleeping host, parks P0 while it warms and refuses P1 with `model_warming` (FR-26).
  Without a gate the host is treated as always ready (mock and static engines).

`submit(job, identity, session_id)` is the M2 extension point: an in-process agent
runtime calls it directly. `job` is opaque here; it is carried for logs and later steps.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .auth import Identity
from .clock import Clock
from .errors import ApiError

log = logging.getLogger("lean_llm_serve.scheduler")
SHUTDOWN_RETRY_AFTER_S = 30  # a restart is quick; clients retry after this


@dataclass(frozen=True)
class SchedulerConfig:
    slots: int = 4
    p1_max_slots: int = 3
    p0_max_depth: int = 20
    p0_max_wait_s: float = 300
    p1_max_depth: int = 10
    p1_max_wait_s: float = 120
    avg_gen_s_default: float = 15

    @classmethod
    def from_settings(cls, s: Any) -> SchedulerConfig:
        return cls(
            slots=s.engine_slots,
            p1_max_slots=s.p1_max_slots,
            p0_max_depth=s.p0_max_depth,
            p0_max_wait_s=s.p0_max_wait_s,
            p1_max_depth=s.p1_max_depth,
            p1_max_wait_s=s.p1_max_wait_s,
            avg_gen_s_default=s.avg_gen_s_default,
        )


class Lease:
    """A held engine slot. Release exactly once (idempotent); also an async context manager."""

    def __init__(self, scheduler: Scheduler, identity: Identity, queue_wait_s: float) -> None:
        self._scheduler = scheduler
        self.identity = identity
        self.queue_wait_s = queue_wait_s
        self._started = scheduler.clock.now()
        self._released = False

    @property
    def queue_wait_ms(self) -> int:
        return int(self.queue_wait_s * 1000)

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._scheduler._release(self)

    async def __aenter__(self) -> Lease:
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.release()


@dataclass
class _Waiter:
    job: Any
    identity: Identity
    session_id: str | None
    enqueued_at: float
    future: asyncio.Future[Lease]
    timer: asyncio.Task[None] | None = field(default=None, repr=False)


class Scheduler:
    def __init__(
        self, config: SchedulerConfig, clock: Clock, gate: Any = None, on_done: Callable[[Identity, float], None] | None = None
    ) -> None:
        self.config = config
        self.clock = clock
        self.gate = gate
        self.on_done = on_done  # called with (identity, seconds the slot was held): GPU-seconds per key (AD-14)
        self._queues: dict[str, deque[_Waiter]] = {"P0": deque(), "P1": deque()}
        self._running_total = 0
        self._running_p1 = 0
        self._running_p1_keys: Counter[str] = Counter()
        self._avg_gen_s = float(config.avg_gen_s_default)
        self._closing = 0  # retry-after seconds once close() ran; 0 = open

    # -- public ------------------------------------------------------------------------

    async def submit(self, job: Any, identity: Identity, session_id: str | None = None) -> Lease:
        """Wait for a slot. Raises ApiError queue_full or queue_wait_timeout; cancel-safe."""
        cfg, tier = self.config, identity.tier
        if self._closing:
            raise self._shutdown_error()
        if self.gate is not None:
            await self.gate.admit(tier, cfg.p0_max_wait_s if tier == "P0" else 0, identity.key_id)
        loop = asyncio.get_running_loop()
        if self._closing:  # closed while parked at the gate
            raise self._shutdown_error()
        waiter = _Waiter(job, identity, session_id, self.clock.now(), loop.create_future())
        queue = self._queues[tier]
        queue.append(waiter)
        self._dispatch()
        if not waiter.future.done():
            max_depth = cfg.p0_max_depth if tier == "P0" else cfg.p1_max_depth
            if len(queue) > max_depth:
                retry = self._retry_after(tier)
                queue.remove(waiter)
                raise ApiError("queue_full", f"{tier} queue is full", retry_after_s=retry)
            max_wait = cfg.p0_max_wait_s if tier == "P0" else cfg.p1_max_wait_s
            waiter.timer = loop.create_task(self._expire(waiter, max_wait))
        try:
            lease = await waiter.future
            if self.gate is not None and tier == "P1":
                self.gate.touch(tier)  # idle timer: only a P1 request that got a slot (T42), and within its allowance
            return lease
        except asyncio.CancelledError:
            self._abandon(waiter)
            raise
        finally:
            if waiter.timer:
                waiter.timer.cancel()

    def close(self, retry_after_s: int = SHUTDOWN_RETRY_AFTER_S) -> int:
        """Shutdown (SIGTERM, AD-56): fail every queued request with a retriable error and refuse new ones.

        Running requests keep their slots and drain. Returns how many queued requests were failed.
        """
        self._closing = retry_after_s
        failed = 0
        for queue in self._queues.values():
            while queue:
                w = queue.popleft()
                if not w.future.done():
                    w.future.set_exception(self._shutdown_error())
                    failed += 1
        return failed

    def _shutdown_error(self) -> ApiError:
        # Reuses queue_wait_timeout (503 + Retry-After): clients already retry it; no new public error code (AD-56).
        return ApiError("queue_wait_timeout", "the service is restarting; retry shortly", retry_after_s=self._closing)

    def stats(self) -> dict[str, int]:
        return {
            "running": self._running_total,
            "running_p1": self._running_p1,
            "queued_p0": len(self._queues["P0"]),
            "queued_p1": len(self._queues["P1"]),
        }

    # -- internals ---------------------------------------------------------------------

    def _dispatch(self) -> None:
        cfg = self.config
        p0, p1 = self._queues["P0"], self._queues["P1"]
        while self._running_total < cfg.slots and p0:
            self._grant(p0.popleft())
        while self._running_total < cfg.slots and not p0 and self._running_p1 < cfg.p1_max_slots:
            nxt = next((w for w in p1 if self._running_p1_keys[w.identity.key_id] == 0), None)
            if nxt is None:
                break
            p1.remove(nxt)
            self._grant(nxt)

    def _grant(self, w: _Waiter) -> None:
        if w.future.done():  # submitter was cancelled before it could take the slot
            return
        self._running_total += 1
        if w.identity.tier == "P1":
            self._running_p1 += 1
            self._running_p1_keys[w.identity.key_id] += 1
        wait = self.clock.now() - w.enqueued_at
        w.future.set_result(Lease(self, w.identity, wait))

    def _release(self, lease: Lease) -> None:
        self._running_total -= 1
        if lease.identity.tier == "P1":
            self._running_p1 -= 1
            self._running_p1_keys[lease.identity.key_id] -= 1
        gen_s = self.clock.now() - lease._started
        if self.on_done:
            try:
                self.on_done(lease.identity, gen_s)
            except Exception:  # a ledger write failure must never leak a slot or stall the queue
                log.warning("on_done failed for key_id=%s", lease.identity.key_id)
        self._avg_gen_s = 0.8 * self._avg_gen_s + 0.2 * max(gen_s, 0.0)  # moving average
        self._dispatch()

    def _abandon(self, w: _Waiter) -> None:
        """The submitter was cancelled (client disconnect): drop from queue or free a granted slot."""
        queue = self._queues[w.identity.tier]
        if w in queue:
            queue.remove(w)
        elif w.future.done() and not w.future.cancelled() and w.future.exception() is None:
            w.future.result().release()

    async def _expire(self, w: _Waiter, max_wait: float) -> None:
        await self.clock.sleep(max_wait)
        queue = self._queues[w.identity.tier]
        if w.future.done() or w not in queue:
            return
        retry = self._retry_after(w.identity.tier)
        queue.remove(w)
        w.future.set_exception(ApiError("queue_wait_timeout", f"waited more than {max_wait:g}s for a slot", retry_after_s=retry))

    def _retry_after(self, tier: str) -> int:
        """clamp(ceil((queued_p0 + queued_p1_ahead + 1) * avg_gen_s / slots), 5, 600).

        Call while the request is still queued: it counts itself out of "ahead".
        """
        ahead = len(self._queues["P0"]) - (1 if tier == "P0" else 0)
        if tier == "P1":
            ahead += len(self._queues["P1"]) - 1
        est = math.ceil((ahead + 1) * self._avg_gen_s / self.config.slots)
        return max(5, min(600, est))

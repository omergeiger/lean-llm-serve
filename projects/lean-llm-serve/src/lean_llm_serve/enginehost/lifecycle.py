"""HostController: wake lifecycle on top of an EngineHost (design 5.2, ADR-0001, ADR-0004).

State machine: asleep -> waking -> ready -> draining -> asleep.

- Single-flight wake: one background task per episode, started by the first admitted request
  (or `wake()` for the CLI); everyone else joins it.
- Ambiguous create: after a create error list by exact name, adopt one, terminate extras, retry
  with backoff up to `wake_max_attempts`, and only while someone waits (S11).
- Ready: poll host status, bind the engine (URL + per-wake key), poll engine health. Rate above
  `max_usd_h` or no health within `wake_timeout_s` terminates the host (S18).
- Sleep: after `idle_s` without `touch()` (the idle hook), after `max_uptime_s`, or on `sleep()`:
  drain running requests up to `drain_s`, terminate with retry until the host reports gone (S17).
- Admission (`admit`): P0 waits for a wake in progress, P1 gets `model_warming` immediately (FR-26).
- `count_tokens` never wakes the host: engine /tokenize only when ready, else chars/3 (design 3, step 4).
- Reconcile at boot: terminate hosts matching `lls-<deployment>-<8 hex>` that we do not track (S16, S19).

P1 wake limits (step 5, design 7.3), only with a `WakeLedger`: `admit` refuses a P1 request with
`rate_limit_exceeded` when the global P1-only awake allowance is used up (even while P0 keeps the
GPU awake) or when the key has no wakes left today and the host is asleep. P0 and CLI wakes are
exempt. Every wake episode writes one `wakes` row when it starts (failed and cancelled wakes count,
joiners never do) and emits `wake_started` with the key id. A meter task splits awake seconds into
P0 and P1-only (`awake_daily`). Idle rule (T42): `touch(tier)` resets the idle timer; P1 touches only
while its allowance remains, and the scheduler calls it only after a slot is granted.

Budget (step 8): with a `budget` (cost.Budget) `admit` refuses by stage first, and `_start_wake`, the one entry of every
wake path (request, retry after failure, `lls engine wake`), re-checks it (S17). `cap_reached` (called by the budget at
the cap) drains and terminates a ready host, or aborts a wake in progress.

`on_event` is called with (name, fields) and must not raise.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..clock import Clock
from ..engine.llamacpp import estimate_tokens
from ..errors import ApiError
from ..wakes import WakeLedger
from .base import EngineHost, HostError, HostInstance

log = logging.getLogger("lean_llm_serve.host")

ASLEEP, WAKING, READY, DRAINING = "asleep", "waking", "ready", "draining"
WAKE_FAILED_RETRY_S = 60
BALANCE_RETRY_S = 3600  # unknown top-up time: ask the caller to come back in an hour
COOLDOWN_MAX_S = 300  # after a failed wake, request-caused wakes pause this long (operator `wake()` does not)


@dataclass(frozen=True)
class HostConfig:
    deployment_id: str
    idle_s: float = 900
    max_uptime_s: float = 8 * 3600
    wake_timeout_s: float = 480
    wake_max_attempts: int = 3
    max_usd_h: float = 0.59
    drain_s: float = 120
    default_wake_s: float = 180
    poll_s: float = 5
    tick_s: float = 10
    max_waiters: int = 20  # P0 requests parked on a wake (same bound as the P0 queue depth)
    p1_wakes_per_key_per_day: int = 2
    p1_awake_allowance_s: float = 7200

    @classmethod
    def from_settings(cls, s: Any) -> HostConfig:
        return cls(
            deployment_id=s.deployment_id,
            idle_s=s.idle_minutes * 60,
            max_uptime_s=s.host_max_uptime_h * 3600,
            wake_timeout_s=s.wake_timeout_s,
            wake_max_attempts=s.wake_max_attempts,
            max_usd_h=s.engine_max_usd_h,
            drain_s=s.request_timeout_s,
            default_wake_s=s.warmup_retry_after_s_default,
            max_waiters=s.p0_max_depth,
            p1_wakes_per_key_per_day=s.p1_wakes_per_key_per_day,
            p1_awake_allowance_s=s.p1_awake_allowance_min_per_day * 60,
        )


class HostController:
    def __init__(
        self,
        host: EngineHost,
        engine: Any,  # LlamaCppEngine-like: bind(url, key), unbind(), health(), tokenize(messages)
        clock: Clock,
        config: HostConfig,
        *,
        running: Callable[[], int] = lambda: 0,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        ledger: WakeLedger | None = None,
    ) -> None:
        self.host, self.engine, self.clock, self.cfg = host, engine, clock, config
        self.running = running
        self.ledger = ledger
        self.budget: Any = None  # cost.Budget: refusal(tier), evaluate(); set by the app
        self._cap_abort = False
        self.p0_active: Callable[[], bool] = lambda: False  # a P0 request is queued or running (awake accounting)
        self._p0_hold_until = 0.0
        self._wake_id: int | None = None
        self._wake_key: str | None = None
        self._meter_last = 0.0
        self._on_event = on_event
        self._name_re = re.compile(rf"lls-{re.escape(config.deployment_id)}-[0-9a-f]{{8}}")
        self._state = ASLEEP
        self._changed: asyncio.Future[None] | None = None
        self._episode = 0
        self._failure: tuple[int, ApiError] | None = None
        self._cooldown_until = 0.0
        self._own_names: set[str] = set()  # pod names this process created: reconcile never reaps them
        self._checking = False
        self._waiters = 0
        self._host_id: str | None = None
        self._created_at = 0.0
        self._wake_started = 0.0
        self._last_touch = 0.0
        self._avg_wake_s = float(config.default_wake_s)
        self._tasks: set[asyncio.Task[Any]] = set()
        self._watch_task: asyncio.Task[Any] | None = None

    # -- public state ------------------------------------------------------------------

    @property
    def state(self) -> str:
        return self._state

    @property
    def ready(self) -> bool:
        return self._state == READY

    def status(self) -> dict[str, Any]:
        now = self.clock.now()
        return {
            "state": self._state,
            "uptime_s": int(now - self._created_at) if self._state in (READY, DRAINING) else 0,
            "idle_s": int(now - self._last_touch) if self._state == READY else 0,
        }

    def touch(self, tier: str = "P0") -> None:
        """Idle hook: a qualifying request (design 7.3) resets the idle timer.

        P1 only while the P1 awake allowance has time left (T5, T42).
        """
        if tier == "P1" and self._allowance_used_up():
            return
        self._last_touch = self.clock.now()

    def _allowance_used_up(self) -> bool:
        return self.ledger is not None and self.ledger.p1_only_s_today() >= self.cfg.p1_awake_allowance_s

    def _check_p1_limits(self, key_id: str | None) -> None:
        """P1 wake limits (FR-21, S12). Counted from the `wakes` table only (AD-7)."""
        if self.ledger is None:
            return
        if self._allowance_used_up():
            raise ApiError("rate_limit_exceeded",
                           "the daily P1 GPU time allowance (p1_awake) is used up; resets at 00:00 UTC",
                           retry_after_s=self.ledger.retry_after_s())
        if (self._state == ASLEEP and key_id is not None
                and self.ledger.wakes_today(key_id) >= self.cfg.p1_wakes_per_key_per_day):
            raise ApiError("rate_limit_exceeded",
                           "the daily limit of GPU wake-ups for this key (p1_wakes) is used up; resets at 00:00 UTC",
                           retry_after_s=self.ledger.retry_after_s())

    # -- token counting (never wakes) --------------------------------------------------

    async def count_tokens(self, messages: list[dict[str, Any]]) -> int:
        if self._state == READY:
            try:
                return await self.engine.tokenize(messages)
            except ApiError:  # engine lost or busy between the check and the call: still never a wake
                pass
        return estimate_tokens(messages)

    # -- admission ---------------------------------------------------------------------

    async def admit(self, tier: str, max_wait_s: float, key_id: str | None = None) -> None:
        """Return once the host is ready. Wakes it when asleep. P1 never waits (FR-26).

        P1 limits are checked first. P1 does not touch the idle timer here: the scheduler does that
        after a slot is granted, so a refused or queued request never keeps the GPU awake.
        """
        self._check_budget(tier)
        if tier == "P1":
            self._check_p1_limits(key_id)
        else:
            self._p0_hold_until = self.clock.now() + self.cfg.idle_s
        deadline = self.clock.now() + max_wait_s
        episode: int | None = None
        counted = tier == "P0"
        self._waiters += counted
        try:
            while True:
                if self._state == READY:
                    if tier == "P0":
                        self.touch()
                    return
                if self._state == ASLEEP:
                    if episode is not None and self._failure and self._failure[0] == episode:
                        raise self._failure[1]  # the wake we waited for failed
                    left = self._cooldown_until - self.clock.now()
                    if self._failure and left > 0:  # a failed wake is not retried by traffic inside its retry-after
                        raise ApiError(self._failure[1].code, self._failure[1].message,
                                       retry_after_s=math.ceil(left))
                    episode = self._start_wake("request", key_id, tier)
                elif self._state == WAKING:
                    episode = self._episode
                if tier != "P0":
                    raise self._warming()
                if self._waiters > self.cfg.max_waiters:
                    raise ApiError("queue_full", "P0 queue is full", retry_after_s=self._warming().retry_after_s or 60)
                remaining = deadline - self.clock.now()
                if remaining <= 0:
                    raise self._warming()  # FR-26: still warming is model_warming, never queue_wait_timeout
                await self._wait_change(remaining)
        finally:
            self._waiters -= counted

    def _check_budget(self, tier: str) -> None:
        err = self.budget.refusal(tier) if self.budget is not None else None
        if err is not None:
            raise err

    def cap_reached(self) -> None:
        """The budget is at the cap (GQ-9 A): drain and terminate a ready host; abort a wake in progress."""
        if self._state == READY:
            self._spawn(self.sleep("cap"))
        elif self._state == WAKING:
            self._cap_abort = True

    def _warming(self) -> ApiError:
        if self._state == WAKING:
            left = self._avg_wake_s - (self.clock.now() - self._wake_started)
        else:
            left = self._avg_wake_s
        return ApiError("model_warming", "the model is starting; retry shortly",
                        retry_after_s=max(5, min(600, math.ceil(left))))

    async def _wait_change(self, timeout: float) -> None:
        if self._changed is None or self._changed.done():
            self._changed = asyncio.get_running_loop().create_future()
        sleeper = asyncio.ensure_future(self.clock.sleep(timeout))
        try:
            await asyncio.wait({self._changed, sleeper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()

    def _set_state(self, state: str) -> None:
        self._state = state
        if self._changed is not None and not self._changed.done():
            self._changed.set_result(None)

    def _emit(self, name: str, **fields: Any) -> None:
        if self._on_event:
            with contextlib.suppress(Exception):
                self._on_event(name, fields)

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # -- wake --------------------------------------------------------------------------

    def wake(self) -> None:
        """Operator wake (admin socket). No-op unless asleep. Raises budget_cap_reached at the cap (S17)."""
        if self._state == ASLEEP:
            self._start_wake("cli", None, "P0")

    def _start_wake(self, cause: str, key_id: str | None, tier: str) -> int:
        self._check_budget(tier)  # S17: every wake path, before the wakes row and any provider call
        self._cap_abort = False
        self._episode += 1
        self._failure = None
        self._wake_started = self.clock.now()
        self._wake_key = key_id
        self._wake_id = self.ledger.start(cause, key_id, tier) if self.ledger else None
        if tier == "P0":
            self._p0_hold_until = self.clock.now() + self.cfg.idle_s
        self._emit("wake_started", wake_id=self._wake_id, cause=cause, key_id=key_id, tier=tier)
        self._set_state(WAKING)
        self._meter_last = self.clock.now()
        self._spawn(self._wake(self._episode, cause))
        if self.ledger:
            self._spawn(self._meter(self._episode))
        return self._episode

    # -- awake accounting --------------------------------------------------------------

    def _flush_meter(self) -> None:
        """Book the seconds since the last flush as P0 (P0 active or held) or P1-only."""
        now = self.clock.now()
        if self.ledger is not None:
            p0 = self.p0_active() or self._waiters > 0 or now < self._p0_hold_until
            self.ledger.add_awake(now - self._meter_last, p0)
        self._meter_last = now

    async def _meter(self, episode: int) -> None:
        while self._episode == episode and self._state != ASLEEP:
            await self.clock.sleep(self.cfg.tick_s)
            if self._episode == episode and self._state != ASLEEP:
                self._flush_meter()

    def _wake_ended(self, reason: str) -> None:
        """The host is gone (or never came up): book the last seconds and close the audit row."""
        if self.ledger is not None:
            self._flush_meter()
            if self._wake_id is not None:
                self.ledger.end(self._wake_id, reason)
        if self.budget is not None:  # stage at sleep (design 7.1); never lets a meter error break the lifecycle
            with contextlib.suppress(Exception):
                self.budget.evaluate()

    async def _wake(self, episode: int, cause: str) -> None:
        name = f"lls-{self.cfg.deployment_id}-{secrets.token_hex(4)}"
        key = secrets.token_urlsafe(32)  # per-wake engine key: memory only (N2)
        self._own_names.add(name)
        inst: HostInstance | None = None
        try:
            inst = await self._create(name, key, cause)
            self._host_id = inst.host_id
            if self.ledger and self._wake_id is not None:
                self.ledger.set_pod(self._wake_id, inst.host_id, inst.rate_usd_h)
            self._check_rate(inst)
            inst = await self._await_ready(inst, key)
        except asyncio.CancelledError:
            self._wake_ended("cancelled")
            raise
        except ApiError as exc:
            await self._fail_wake(episode, exc, name, inst)
            return
        except Exception as exc:  # defensive: never leave the state stuck in `waking`
            log.error("wake_error type=%s", type(exc).__name__)
            await self._fail_wake(episode, ApiError("model_warming", "engine start failed",
                                                    retry_after_s=WAKE_FAILED_RETRY_S), name, inst)
            return
        now = self.clock.now()
        self._avg_wake_s = 0.5 * self._avg_wake_s + 0.5 * (now - self._wake_started)
        self._created_at, self._last_touch = self._wake_started, now
        if self.ledger:
            if self._wake_id is not None:
                self.ledger.ready(self._wake_id)
            if self._wake_key:  # create-to-ready time is allocated to the key that triggered the wake (AD-14)
                self.ledger.add_gpu_s(self._wake_key, now - self._wake_started)
        self._set_state(READY)
        self._emit("wake_ready", host_id=inst.host_id, seconds=now - self._wake_started)
        self._watch_task = self._spawn(self._watch())

    async def _create(self, name: str, key: str, cause: str) -> HostInstance:
        for attempt in range(self.cfg.wake_max_attempts):
            try:
                return await self.host.create(name, key)
            except HostError as exc:
                if exc.kind == "insufficient_balance":
                    raise ApiError("budget_cap_reached", "the GPU provider balance is exhausted",
                                   retry_after_s=BALANCE_RETRY_S) from None
                if exc.kind == "unauthorized":
                    log.error("host_auth_failed")
                    raise ApiError("internal_error", "engine host unavailable") from None
                found = [i for i in await self._list(name) if i.name == name]  # ambiguous create (S11)
                if found:
                    for extra in found[1:]:
                        self._spawn(self._terminate_confirmed(extra.host_id))
                    return found[0]
                wanted = self._waiters > 0 or cause != "request"  # no retries when nobody is waiting
                if attempt + 1 >= self.cfg.wake_max_attempts or not wanted:
                    break
                await self.clock.sleep(min(5 * 3**attempt, 60))
        raise ApiError("model_warming", "could not start the engine host", retry_after_s=WAKE_FAILED_RETRY_S)

    async def _list(self, name: str) -> list[HostInstance]:
        try:
            return await self.host.list_named(name)
        except HostError:
            return []

    def _check_rate(self, inst: HostInstance) -> None:
        # Fail closed: a host that reports no rate cannot be shown to be within the cap (S18, R18).
        if inst.rate_usd_h is None or inst.rate_usd_h > self.cfg.max_usd_h:
            raise ApiError("model_warming", "engine host rate unknown or above the configured maximum",
                           retry_after_s=WAKE_FAILED_RETRY_S)

    async def _await_ready(self, inst: HostInstance, key: str) -> HostInstance:
        bound = False
        while True:
            if self._cap_abort:
                raise ApiError("budget_cap_reached", "the monthly GPU budget is used up",
                               retry_after_s=self.budget.retry_after_s())
            if self.clock.now() - self._wake_started >= self.cfg.wake_timeout_s:
                raise ApiError("model_warming", "engine start timed out", retry_after_s=WAKE_FAILED_RETRY_S)
            try:
                inst = await self.host.status(inst.host_id)
            except HostError:
                pass  # transient provider error: keep polling until the timeout
            else:
                if inst.state == "gone":
                    raise ApiError("model_warming", "engine host disappeared", retry_after_s=WAKE_FAILED_RETRY_S)
                self._check_rate(inst)
                if inst.state == "running" and inst.url:
                    if not bound:
                        self.engine.bind(inst.url, key)
                        bound = True
                    if await self.engine.health():
                        return inst
            await self.clock.sleep(self.cfg.poll_s)

    async def _fail_wake(self, episode: int, exc: ApiError, name: str, inst: HostInstance | None) -> None:
        self.engine.unbind()
        victims = {inst.host_id} if inst else set()
        victims |= {i.host_id for i in await self._list(name) if i.name == name}
        for host_id in victims:
            await self._terminate_confirmed(host_id)
        self._host_id = None
        self._wake_ended("cap" if self._cap_abort else "failed")
        self._failure = (episode, exc)
        self._cooldown_until = self.clock.now() + min(exc.retry_after_s or WAKE_FAILED_RETRY_S, COOLDOWN_MAX_S)
        self._emit("wake_failed", episode=episode, code=exc.code)
        self._set_state(ASLEEP)

    async def _terminate_confirmed(self, host_id: str) -> None:
        """Terminate and re-check until the provider reports gone; backoff, never gives up (S17)."""
        delay = 1.0
        while True:
            try:
                await self.host.terminate(host_id)
                if (await self.host.status(host_id)).state == "gone":
                    return
            except HostError:
                pass
            await self.clock.sleep(delay)
            delay = min(delay * 2, 60.0)

    # -- sleep -------------------------------------------------------------------------

    async def _watch(self) -> None:
        while True:
            await self.clock.sleep(self.cfg.tick_s)
            now = self.clock.now()
            if now - self._created_at >= self.cfg.max_uptime_s:
                await self.sleep("max_uptime")
                return
            if now - self._last_touch >= self.cfg.idle_s:
                await self.sleep("idle")
                return

    async def sleep(self, reason: str = "cli") -> None:
        """Drain, terminate, confirm. Also the entry point for the cap (`cap_reached`) and `lls engine sleep`."""
        if self._state != READY:
            return
        self._set_state(DRAINING)
        if self._watch_task and self._watch_task is not asyncio.current_task():
            self._watch_task.cancel()
        drain_until = self.clock.now() + self.cfg.drain_s
        while self.running() > 0 and self.clock.now() < drain_until:
            await self.clock.sleep(1)
        host_id = self._host_id
        self.engine.unbind()  # the per-wake key is discarded here (N2)
        if host_id:
            await self._terminate_confirmed(host_id)
        self._host_id = None
        self._wake_ended(reason)
        self._emit("sleep", reason=reason)
        self._set_state(ASLEEP)

    # -- host lost ---------------------------------------------------------------------

    def host_lost(self) -> None:
        """Engine connection failed. Check the provider; if the host is gone, reset to asleep."""
        if self._state == READY and not self._checking:  # one provider status call at a time, however many requests fail
            self._checking = True
            self._spawn(self._check_lost())

    async def _check_lost(self) -> None:
        try:
            await self._check_lost_once()
        finally:
            self._checking = False

    async def _check_lost_once(self) -> None:
        if self._state != READY or not self._host_id:
            return
        try:
            gone = (await self.host.status(self._host_id)).state == "gone"
        except HostError:
            return  # inconclusive: the next failure checks again
        if gone and self._state == READY:
            if self._watch_task:
                self._watch_task.cancel()
            self.engine.unbind()
            self._host_id = None
            self._wake_ended("lost")
            self._emit("host_lost")
            self._set_state(ASLEEP)

    # -- boot --------------------------------------------------------------------------

    async def reconcile(self) -> int:
        """Terminate untracked hosts named for this deployment. Others are never touched (S19)."""
        try:
            found = await self.host.list_named(f"lls-{self.cfg.deployment_id}-")
        except HostError:
            log.warning("reconcile_failed")
            return 0
        orphans = [i for i in found if self._name_re.fullmatch(i.name) and i.host_id != self._host_id
                   and i.name not in self._own_names]
        for inst in orphans:
            await self._terminate_confirmed(inst.host_id)
        return len(orphans)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

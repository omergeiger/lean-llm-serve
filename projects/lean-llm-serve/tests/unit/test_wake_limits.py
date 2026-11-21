"""P1 wake limits, awake allowance, idle-timer rule, wakes audit and GPU-seconds (step 5; FR-21, T27, T37, T42, AD-7, AD-14)."""

import asyncio

import pytest

from conftest import run
from lean_llm_serve.auth import Identity
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.enginehost.base import HostError
from lean_llm_serve.enginehost.lifecycle import ASLEEP, READY, WAKING, HostConfig, HostController
from lean_llm_serve.enginehost.mock import MockHost
from lean_llm_serve.errors import ApiError
from lean_llm_serve.scheduler import Scheduler, SchedulerConfig
from lean_llm_serve.store import Store
from lean_llm_serve.wakes import WakeLedger

NOON = 1_700_000_000.0 - 36_000  # 2023-11-14 12:13:20 UTC: plenty of day left for the tests below


def build(*, wakes=2, allowance_s=7200, events=None, host_kw=None, **cfg):
    clock = FakeClock(wall_start=NOON)
    store = Store.open(":memory:")
    ledger = WakeLedger(store, clock)
    host = MockHost(clock, **(host_kw or {}))
    config = HostConfig("d", idle_s=900, p1_wakes_per_key_per_day=wakes, p1_awake_allowance_s=allowance_s, **cfg)
    on_event = (lambda n, f: events.append((n, f))) if events is not None else None
    ctl = HostController(host, MockEngine(), clock, config, ledger=ledger, on_event=on_event)
    return clock, store, ledger, host, ctl


async def wake_p1(clock, ctl, key):
    with pytest.raises(ApiError) as e:
        await ctl.admit("P1", 0, key)
    assert e.value.code == "model_warming"
    await clock.advance(30)
    assert ctl.state == READY


def rows(store):
    return store.conn.execute("SELECT * FROM wakes ORDER BY id").fetchall()


def test_wake_writes_one_row_and_wake_started_event_with_key_id():
    async def go():
        events = []
        clock, store, ledger, host, ctl = build(events=events, host_kw={"ready_after_s": 20})
        for key in ("k1", "k2", "k1"):  # the second and third find the host waking: joiners, no wake of their own
            with pytest.raises(ApiError):
                await ctl.admit("P1", 0, key)
        await clock.advance(30)
        r = rows(store)
        assert len(r) == 1 and (r[0]["key_id"], r[0]["tier"], r[0]["cause"]) == ("k1", "P1", "request")
        assert r[0]["pod_id"] == "mockpod1" and r[0]["ready_at"] is not None and r[0]["ended_at"] is None
        started = [f for n, f in events if n == "wake_started"]
        assert len(started) == 1 and started[0]["key_id"] == "k1" and started[0]["wake_id"] == r[0]["id"]
        assert ledger.wakes_today("k1") == 1 and ledger.wakes_today("k2") == 0
        await ctl.sleep("idle")
        assert rows(store)[0]["end_reason"] == "idle" and rows(store)[0]["ended_at"] is not None

    run(go())


def test_third_wake_for_a_key_is_refused_while_asleep_but_an_awake_gpu_does_not_count():
    async def go():
        clock, store, ledger, host, ctl = build(wakes=2)
        for _ in range(2):
            await wake_p1(clock, ctl, "k1")
            await ctl.admit("P1", 0, "k1")  # awake: admitted, not counted
            await ctl.admit("P1", 0, "k1")
            await ctl.sleep("cli")
        assert ledger.wakes_today("k1") == 2
        with pytest.raises(ApiError) as e:
            await ctl.admit("P1", 0, "k1")
        assert e.value.code == "rate_limit_exceeded" and "p1_wakes" in e.value.message
        assert 0 < e.value.retry_after_s <= 86400 and len(rows(store)) == 2 and ctl.state == ASLEEP
        await wake_p1(clock, ctl, "k2")  # another key is unaffected
        await ctl.admit("P1", 0, "k1")  # k1 is over its wakes but the GPU is already awake: not a wake

    run(go())


def test_failed_and_cancelled_wakes_count():
    async def go():
        clock, store, ledger, host, ctl = build(wakes=2, host_kw={"create_failures": [HostError("no_capacity")]})
        with pytest.raises(ApiError):
            await ctl.admit("P1", 0, "k1")
        await clock.advance(5)
        assert ctl.state == ASLEEP and ledger.wakes_today("k1") == 1
        assert rows(store)[0]["end_reason"] == "failed" and rows(store)[0]["ended_at"] is not None
        await clock.advance(400)  # past the failed-wake cooldown
        host.ready_after_s = 1000
        with pytest.raises(ApiError):
            await ctl.admit("P1", 0, "k1")
        await clock.advance(5)
        assert ctl.state == WAKING
        await ctl.close()  # cancels the wake in flight
        assert [r["end_reason"] for r in rows(store)] == ["failed", "cancelled"]
        assert ledger.wakes_today("k1") == 2

    run(go())


def test_p0_and_cli_wakes_are_exempt_and_do_not_count_against_p1_keys():
    async def go():
        clock, store, ledger, host, ctl = build(wakes=1)
        for _ in range(3):
            w = asyncio.ensure_future(ctl.admit("P0", 60, "admin"))
            await clock.advance(5)
            assert w.done() and w.exception() is None
            await ctl.sleep("cli")
        ctl.wake()
        await clock.advance(5)
        assert ctl.state == READY
        assert [(r["tier"], r["cause"]) for r in rows(store)] == [("P0", "request")] * 3 + [("P0", "cli")]
        assert ledger.wakes_today("admin") == 0
        await ctl.sleep("cli")
        await wake_p1(clock, ctl, "admin")  # P1 count starts from zero for a key with only P0 rows

    run(go())


def test_allowance_exhausted_refuses_p1_while_p0_keeps_the_gpu_awake_and_stops_p1_idle_resets():
    async def go():
        clock, store, ledger, host, ctl = build(allowance_s=120, wakes=5)
        await wake_p1(clock, ctl, "k1")  # P1-only awake time starts counting
        await clock.advance(100)
        assert 100 <= ledger.p1_only_s_today() <= 140
        await clock.advance(30)
        assert ledger.p1_only_s_today() >= 120
        before = ledger.p1_only_s_today()
        # P1 is refused even though the GPU is awake, and the refused request does not touch the idle timer
        idle_before = ctl.status()["idle_s"]
        with pytest.raises(ApiError) as e:
            await ctl.admit("P1", 0, "k1")
        assert e.value.code == "rate_limit_exceeded" and "p1_awake" in e.value.message
        assert 0 < e.value.retry_after_s <= 86400
        ctl.touch("P1")  # a granted P1 request past the allowance must not reset idle either
        assert ctl.status()["idle_s"] >= idle_before
        # P0 traffic keeps the GPU awake and is exempt; its awake time is P0 time, not P1-only
        for _ in range(4):
            await ctl.admit("P0", 60, "admin")  # P0 admission holds the GPU (and books its time as P0) for IDLE_MINUTES
            await clock.advance(600)
        assert ctl.state == READY and ledger.p1_only_s_today() - before < 30
        with pytest.raises(ApiError) as e2:
            await ctl.admit("P1", 0, "k2")  # any P1 key, while P0 holds the GPU
        assert e2.value.code == "rate_limit_exceeded"

    run(go())


def test_p1_idle_touch_resets_only_inside_the_allowance():
    async def go():
        clock, store, ledger, host, ctl = build(allowance_s=10_000)
        await wake_p1(clock, ctl, "k1")
        await clock.advance(500)
        ctl.touch("P1")
        assert ctl.status()["idle_s"] == 0

    run(go())


def sched(ctl, clock, **cfg):
    return Scheduler(SchedulerConfig(slots=2, p1_max_slots=1, p1_max_depth=0, **cfg), clock, gate=ctl)


def test_p1_request_refused_by_the_scheduler_does_not_reset_the_idle_timer():
    async def go():
        clock, store, ledger, host, ctl = build()
        await wake_p1(clock, ctl, "a")
        s = sched(ctl, clock)
        lease = await s.submit(None, Identity("a", "P1", "a"))  # granted: touches idle
        await clock.advance(600)
        assert ctl.status()["idle_s"] == 600
        with pytest.raises(ApiError) as e:  # P1 slot taken and depth 0: queue_full
            await s.submit(None, Identity("b", "P1", "b"))
        assert e.value.code == "queue_full"
        assert ctl.status()["idle_s"] == 600  # the refused request did not keep the GPU awake
        await clock.advance(310)
        assert ctl.state == ASLEEP
        lease.release()

    run(go())


def test_p1_request_queued_on_a_per_key_cap_does_not_touch_until_granted():
    async def go():
        clock, store, ledger, host, ctl = build()
        await wake_p1(clock, ctl, "a")
        s = Scheduler(SchedulerConfig(slots=2, p1_max_slots=1, p1_max_depth=5), clock, gate=ctl)
        first = await s.submit(None, Identity("a", "P1", "a"))
        await clock.advance(300)
        waiting = asyncio.ensure_future(s.submit(None, Identity("b", "P1", "b")))
        await clock.advance(100)
        assert not waiting.done() and ctl.status()["idle_s"] == 400
        first.release()
        await clock.advance(1)
        assert waiting.done() and ctl.status()["idle_s"] < 5
        waiting.result().release()

    run(go())


def test_gpu_seconds_per_key_wake_time_and_generation_time():
    async def go():
        clock, store, ledger, host, ctl = build(host_kw={"ready_after_s": 20})
        s = Scheduler(
            SchedulerConfig(slots=2, p1_max_slots=1),
            clock,
            gate=ctl,
            on_done=lambda ident, secs: ledger.add_gpu_s(ident.key_id, secs),
        )
        with pytest.raises(ApiError):
            await ctl.admit("P1", 0, "k1")
        await clock.advance(30)  # ready after about 20-25 s (poll step)
        wake_s = ledger.gpu_s_today("k1")
        assert 20 <= wake_s <= 30 and ledger.gpu_s_today("k2") == 0
        lease = await s.submit(None, Identity("k2", "P1", "k2"))
        await clock.advance(7)
        lease.release()
        assert ledger.gpu_s_today("k2") == 7 and ledger.gpu_s_today("k1") == wake_s

    run(go())


def test_awake_time_is_booked_in_awake_daily_as_p1_only_when_no_p0_is_active():
    async def go():
        clock, store, ledger, host, ctl = build(allowance_s=10_000)
        await wake_p1(clock, ctl, "k1")
        await clock.advance(300)
        assert 300 <= ledger.p1_only_s_today() <= 340
        row = store.conn.execute("SELECT p0_s FROM awake_daily").fetchone()
        assert row["p0_s"] == 0

    run(go())


def test_ledger_failure_on_release_does_not_leak_the_slot():
    async def go():
        clock, store, ledger, host, ctl = build()
        await wake_p1(clock, ctl, "a")

        def boom(ident, secs):
            raise RuntimeError("db is locked")

        s = Scheduler(SchedulerConfig(slots=1, p1_max_slots=1, p1_max_depth=0), clock, gate=ctl, on_done=boom)
        lease = await s.submit(None, Identity("a", "P1", "a"))
        lease.release()
        assert s.stats()["running"] == 0
        (await s.submit(None, Identity("b", "P1", "b"))).release()

    run(go())

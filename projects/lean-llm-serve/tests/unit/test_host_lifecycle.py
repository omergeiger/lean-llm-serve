"""HostController with MockHost, MockEngine and a fake clock: no provider, no network (FR-26, FR-27)."""

import asyncio
import re

import pytest

from conftest import run
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.enginehost.base import HostError
from lean_llm_serve.enginehost.lifecycle import ASLEEP, DRAINING, READY, WAKING, HostConfig, HostController
from lean_llm_serve.enginehost.mock import MockHost
from lean_llm_serve.errors import ApiError


def build(host_kw=None, running=lambda: 0, **cfg):
    clock = FakeClock()
    host = MockHost(clock, **(host_kw or {}))
    engine = MockEngine()
    config = HostConfig("d", **{"idle_s": 900, "max_uptime_s": 8 * 3600, "wake_timeout_s": 480, **cfg})
    return clock, host, engine, HostController(host, engine, clock, config, running=running)


async def warm(clock, ctl):
    """Trigger a wake with a P1 request and let it finish."""
    with pytest.raises(ApiError):
        await ctl.admit("P1", 0)
    await clock.advance(30)
    assert ctl.state == READY


def test_p1_gets_model_warming_with_retry_after_and_starts_one_wake():
    async def go():
        clock, host, engine, ctl = build(host_kw={"ready_after_s": 60})
        for _ in range(3):
            with pytest.raises(ApiError) as e:
                await ctl.admit("P1", 0)
            assert e.value.code == "model_warming" and 5 <= e.value.retry_after_s <= 600
        await clock.advance(1)
        creates = [c for c in host.calls if c[0] == "create"]
        assert ctl.state == WAKING and len(creates) == 1  # single-flight: three requests, one create
        assert re.fullmatch(r"lls-d-[0-9a-f]{8}", creates[0][1])
        await clock.advance(70)
        assert ctl.state == READY and engine.endpoint[0] == host.url and len(engine.endpoint[1]) >= 32
        await ctl.admit("P1", 0)  # ready: admitted

    run(go())


def test_p0_waits_for_the_wake_and_all_waiters_share_one_pod():
    async def go():
        clock, host, _, ctl = build(host_kw={"ready_after_s": 60})
        waiters = [asyncio.ensure_future(ctl.admit("P0", 300)) for _ in range(5)]
        await clock.advance(30)
        assert not any(w.done() for w in waiters) and ctl.state == WAKING
        await clock.advance(60)
        assert all(w.done() and w.exception() is None for w in waiters)
        assert len(host.pods) == 1

    run(go())


def test_p0_wait_expiring_while_warming_is_model_warming_not_queue_timeout():
    async def go():
        clock, _, _, ctl = build(host_kw={"ready_after_s": 1000}, wake_timeout_s=2000)
        w = asyncio.ensure_future(ctl.admit("P0", 100))
        await clock.advance(101)
        assert isinstance(w.exception(), ApiError) and w.exception().code == "model_warming"

    run(go())


def test_wake_failure_reaches_waiting_p0_and_state_returns_to_asleep():
    async def go():
        err = HostError("no_capacity")
        clock, host, _, ctl = build(host_kw={"create_failures": [err, err, err]})
        w = asyncio.ensure_future(ctl.admit("P0", 300))
        await clock.advance(200)
        e = w.exception()
        assert e.code == "model_warming" and e.retry_after_s == 60
        assert ctl.state == ASLEEP and sum(c[0] == "create" for c in host.calls) == 3  # WAKE_MAX_ATTEMPTS
        assert host.live == []

    run(go())


def test_insufficient_balance_maps_to_budget_cap_reached():
    async def go():
        clock, _, _, ctl = build(host_kw={"create_failures": [HostError("insufficient_balance")]})
        w = asyncio.ensure_future(ctl.admit("P0", 300))
        await clock.advance(1)
        assert w.exception().code == "budget_cap_reached" and w.exception().retry_after_s > 0

    run(go())


def test_no_retries_when_nobody_waits():
    async def go():
        clock, host, _, ctl = build(host_kw={"create_failures": [HostError("no_capacity")] * 3})
        with pytest.raises(ApiError):
            await ctl.admit("P1", 0)  # P1 never waits, so a failed create is not retried
        await clock.advance(100)
        assert sum(c[0] == "create" for c in host.calls) == 1 and ctl.state == ASLEEP

    run(go())


def test_ambiguous_create_adopts_the_pod_that_landed():
    async def go():
        clock, host, engine, ctl = build(
            host_kw={"create_failures": [HostError("error")], "create_lands_despite_error": True})
        w = asyncio.ensure_future(ctl.admit("P0", 300))
        await clock.advance(30)
        assert w.exception() is None and ctl.state == READY
        assert len(host.live) == 1 and sum(c[0] == "create" for c in host.calls) == 1

    run(go())


def test_wake_timeout_terminates_the_host():
    async def go():
        clock, host, engine, ctl = build(host_kw={"ready_after_s": 10_000}, wake_timeout_s=60)
        w = asyncio.ensure_future(ctl.admit("P0", 300))
        await clock.advance(70)
        assert w.exception().code == "model_warming" and ctl.state == ASLEEP
        assert host.live == [] and engine.endpoint is None

    run(go())


def test_rate_above_maximum_aborts_the_wake():
    async def go():
        clock, host, _, ctl = build(host_kw={"rate_usd_h": 1.50}, max_usd_h=0.59)
        w = asyncio.ensure_future(ctl.admit("P0", 300))
        await clock.advance(10)
        assert w.exception().code == "model_warming" and host.live == [] and ctl.state == ASLEEP

    run(go())


def test_unknown_rate_fails_closed_and_terminates():
    async def go():
        clock, host, _, ctl = build(host_kw={"rate_usd_h": None}, max_usd_h=0.59)
        w = asyncio.ensure_future(ctl.admit("P0", 300))
        await clock.advance(10)
        assert w.exception().code == "model_warming" and host.live == [] and ctl.state == ASLEEP

    run(go())


def test_idle_timer_resets_on_touch_then_sleeps_and_discards_key():
    async def go():
        clock, host, engine, ctl = build(idle_s=900)
        await warm(clock, ctl)
        await clock.advance(800)
        ctl.touch()
        await clock.advance(800)
        assert ctl.state == READY  # reset 800 s ago
        await clock.advance(200)
        assert ctl.state == ASLEEP and host.live == [] and engine.endpoint is None

    run(go())


def test_max_uptime_ceiling_applies_even_with_constant_activity():
    async def go():
        clock, host, _, ctl = build(idle_s=900, max_uptime_s=3600)
        await warm(clock, ctl)
        for _ in range(7):
            await clock.advance(600)
            ctl.touch()
        assert ctl.state == ASLEEP and host.live == []

    run(go())


def test_sleep_drains_running_requests_before_terminating():
    async def go():
        busy = [1]
        clock, host, _, ctl = build(running=lambda: busy[0], drain_s=120)
        await warm(clock, ctl)
        task = asyncio.ensure_future(ctl.sleep("cli"))
        await clock.advance(30)
        assert ctl.state == DRAINING and host.live  # still running work
        with pytest.raises(ApiError):
            await ctl.admit("P1", 0)  # nothing new during the drain
        busy[0] = 0
        await clock.advance(5)
        assert task.done() and ctl.state == ASLEEP and host.live == []

    run(go())


def test_drain_is_bounded_by_the_timeout():
    async def go():
        clock, host, _, ctl = build(running=lambda: 1, drain_s=60)
        await warm(clock, ctl)
        asyncio.ensure_future(ctl.sleep("cli"))
        await clock.advance(70)
        assert ctl.state == ASLEEP and host.live == []

    run(go())


def test_terminate_is_retried_until_the_provider_confirms():
    async def go():
        clock, host, _, ctl = build(host_kw={"terminate_failures": 3})
        await warm(clock, ctl)
        asyncio.ensure_future(ctl.sleep("cli"))
        await clock.advance(1)
        assert ctl.state == DRAINING  # not asleep until confirmed gone: no duplicate wake can start
        await clock.advance(30)
        assert ctl.state == ASLEEP and host.live == []
        assert sum(c[0] == "terminate" for c in host.calls) == 4

    run(go())


def test_wake_after_sleep_makes_a_new_pod_with_a_new_key():
    async def go():
        clock, host, engine, ctl = build()
        await warm(clock, ctl)
        first = engine.endpoint[1]
        await ctl.sleep("cli")
        await warm(clock, ctl)
        assert engine.endpoint[1] != first and len(host.pods) == 2

    run(go())


def test_count_tokens_never_wakes_and_uses_chars_over_three_while_asleep():
    async def go():
        clock, host, engine, ctl = build()
        msgs = [{"role": "user", "content": "x" * 30}]
        assert await ctl.count_tokens(msgs) == 10
        assert host.calls == [] and ctl.state == ASLEEP
        await warm(clock, ctl)
        assert await ctl.count_tokens(msgs) == 1  # MockEngine: whitespace split

    run(go())


def test_host_lost_resets_to_asleep_only_when_provider_confirms():
    async def go():
        clock, host, engine, ctl = build()
        await warm(clock, ctl)
        ctl.host_lost()
        await clock.advance(1)
        assert ctl.state == READY  # provider says the pod is alive: a blip, not a loss
        host.lose(host.live[0])
        ctl.host_lost()
        await clock.advance(1)
        assert ctl.state == ASLEEP and engine.endpoint is None

    run(go())


def test_reconcile_reaps_only_our_untracked_hosts():
    async def go():
        clock, host, _, ctl = build()
        ours = host.add_foreign("lls-d-aabbccdd")
        other_deploy = host.add_foreign("lls-d-x-aabbccdd")  # deployment "d-x": prefix collision
        unrelated = host.add_foreign("someone-elses-pod")
        assert await ctl.reconcile() == 1
        assert ours not in host.live and other_deploy in host.live and unrelated in host.live

    run(go())


def test_operator_wake_and_status():
    async def go():
        clock, _, _, ctl = build()
        ctl.wake()
        await clock.advance(10)
        st = ctl.status()
        assert st["state"] == READY and st["idle_s"] >= 0

    run(go())


def test_failed_wake_is_not_retried_by_traffic_inside_its_retry_after():
    async def go():
        clock, host, _, ctl = build(host_kw={"create_failures": [HostError("no_capacity")] * 6})
        with pytest.raises(ApiError):
            await ctl.admit("P1", 0)  # starts wake 1 (one attempt: nobody waits)
        await clock.advance(5)
        assert ctl.state == ASLEEP and sum(c[0] == "create" for c in host.calls) == 1
        for _ in range(5):  # a P1 key hammering: no new provider calls during the cooldown
            with pytest.raises(ApiError) as e:
                await ctl.admit("P1", 0)
            assert e.value.code == "model_warming" and 1 <= e.value.retry_after_s <= 60
        assert sum(c[0] == "create" for c in host.calls) == 1
        await clock.advance(61)
        with pytest.raises(ApiError):
            await ctl.admit("P1", 0)
        await clock.advance(1)
        assert sum(c[0] == "create" for c in host.calls) == 2  # cooldown over: one new wake
        ctl.wake()  # the operator is never throttled
        await clock.advance(1)
        assert sum(c[0] == "create" for c in host.calls) == 3

    run(go())


def test_count_tokens_falls_back_to_the_estimate_when_the_engine_call_fails():
    async def go():
        clock, host, engine, ctl = build()
        await warm(clock, ctl)

        async def boom(messages):
            raise ApiError("model_warming", "engine connection lost", retry_after_s=60)

        engine.tokenize = boom
        assert await ctl.count_tokens([{"role": "user", "content": "x" * 30}]) == 10

    run(go())


def test_host_lost_storm_makes_one_provider_status_call():
    async def go():
        clock, host, _, ctl = build()
        await warm(clock, ctl)
        before = sum(c[0] == "status" for c in host.calls)
        for _ in range(50):
            ctl.host_lost()
        await clock.advance(1)
        assert sum(c[0] == "status" for c in host.calls) - before == 1
        ctl.host_lost()  # the flag is released afterwards
        await clock.advance(1)
        assert sum(c[0] == "status" for c in host.calls) - before == 2

    run(go())


def test_reconcile_never_reaps_a_pod_this_process_just_created():
    async def go():
        clock, host, _, ctl = build(host_kw={"ready_after_s": 60})
        with pytest.raises(ApiError):
            await ctl.admit("P1", 0)
        await clock.advance(1)
        ctl._host_id = None  # the window between the provider creating the pod and us recording its id
        assert await ctl.reconcile() == 0 and len(host.live) == 1

    run(go())


def test_credential_rejection_does_not_reach_callers_verbatim():
    async def go():
        clock, host, _, ctl = build(host_kw={"create_failures": [HostError("unauthorized")]})
        w = asyncio.ensure_future(ctl.admit("P0", 300))
        await clock.advance(1)
        e = w.exception()
        assert e.code == "internal_error" and "credential" not in e.message and "key" not in e.message.lower()

    run(go())

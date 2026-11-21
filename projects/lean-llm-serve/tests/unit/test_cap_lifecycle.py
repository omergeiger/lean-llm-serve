"""Behavior at the cap (GQ-9 A, S17, S18, T31) through HostController + MockHost + Budget with a fake clock."""

import asyncio
import calendar
import math

import pytest

from conftest import run
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.cost import Budget, BudgetConfig, budget_loop
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.enginehost.lifecycle import ASLEEP, DRAINING, READY, WAKING, HostConfig, HostController
from lean_llm_serve.enginehost.mock import MockHost
from lean_llm_serve.errors import ApiError
from lean_llm_serve.store import Store
from lean_llm_serve.wakes import WakeLedger

H = 3600
NOV10 = calendar.timegm((2026, 11, 10, 0, 0, 0))


def rig(budget_usd=1.0, rate=1.0, host_kw=None):
    """$1/h pod against a $1 budget: the cap is exactly one awake hour."""
    clock = FakeClock(wall_start=NOV10)
    store = Store.open(":memory:")
    ledger = WakeLedger(store, clock)
    host = MockHost(clock, rate_usd_h=rate, **(host_kw or {}))
    cfg = HostConfig("d", idle_s=1e9, max_uptime_s=1e9, drain_s=120, wake_timeout_s=480, max_usd_h=1.0)
    ctl = HostController(host, MockEngine(), clock, cfg, ledger=ledger)
    budget = Budget(store, clock, BudgetConfig(budget_usd=budget_usd, fixed_usd=0.0, max_usd_h=1.0))
    ctl.budget, budget.on_cap = budget, ctl.cap_reached
    return clock, store, ledger, host, ctl, budget


def reasons(store):
    return [r["end_reason"] for r in store.conn.execute("SELECT end_reason FROM wakes ORDER BY id")]


def test_cap_drains_running_requests_terminates_the_pod_persists_cap_state_and_refuses_everyone():
    async def go():
        clock, store, _, host, ctl, budget = rig()
        running = [1]
        ctl.running = lambda: running[0]
        ctl.wake()
        await clock.advance(10)
        assert ctl.state == READY
        ticker = asyncio.ensure_future(budget_loop(budget, ctl, clock))
        await clock.advance(H - 30)
        assert ctl.state == READY  # not at the cap yet
        await clock.advance(120)
        assert ctl.state == DRAINING and len(host.live) == 1  # cap hit: a running request finishes first
        for tier in ("P0", "P1"):
            with pytest.raises(ApiError) as e:
                await ctl.admit(tier, 5)
            assert e.value.code == "budget_cap_reached" and e.value.retry_after_s > 0
        running[0] = 0
        await clock.advance(2)
        assert ctl.state == ASLEEP and host.live == [] and reasons(store) == ["cap"]
        assert store.conn.execute("SELECT cap_state FROM meter").fetchone()[0] == "capped"
        ticker.cancel()

    run(go())


def test_drain_is_bounded_by_request_timeout_then_the_pod_is_terminated():
    async def go():
        clock, _, _, host, ctl, budget = rig()
        ctl.running = lambda: 1  # never finishes
        ctl.wake()
        await clock.advance(10)
        await clock.advance(H)
        budget.evaluate()
        await clock.advance(1)
        assert ctl.state == DRAINING
        await clock.advance(125)  # REQUEST_TIMEOUT_S (drain_s) = 120
        assert ctl.state == ASLEEP and host.live == []

    run(go())


def test_terminate_failures_at_the_cap_are_retried_until_the_provider_confirms():
    async def go():
        clock, _, _, host, ctl, budget = rig(host_kw={"terminate_failures": 3})
        ctl.wake()
        await clock.advance(10)
        await clock.advance(H)
        budget.evaluate()
        await clock.advance(20)
        assert ctl.state == ASLEEP and host.live == []
        assert sum(c[0] == "terminate" for c in host.calls) >= 4

    run(go())


def test_every_wake_path_is_refused_at_the_cap_and_raising_the_budget_is_the_only_way_back():
    async def go():
        clock, store, _, host, ctl, budget = rig()
        ctl.wake()
        await clock.advance(10)
        await clock.advance(H)
        budget.evaluate()
        await clock.advance(5)
        assert ctl.state == ASLEEP
        creates = sum(c[0] == "create" for c in host.calls)
        with pytest.raises(ApiError) as e:
            ctl.wake()  # lls engine wake
        assert e.value.code == "budget_cap_reached"
        for tier in ("P0", "P1"):
            with pytest.raises(ApiError):
                await ctl.admit(tier, 5, "k1")  # request wake
        assert sum(c[0] == "create" for c in host.calls) == creates and ctl.state == ASLEEP
        assert len(store.conn.execute("SELECT 1 FROM wakes").fetchall()) == 1  # no wakes row for refused wakes
        budget.set_budget(5.0)
        ctl.wake()
        await clock.advance(10)
        assert ctl.state == READY

    run(go())


def test_cap_during_a_wake_in_progress_aborts_it_and_the_waiting_p0_gets_budget_cap_reached():
    async def go():
        clock, store, _, host, ctl, budget = rig(host_kw={"ready_after_s": 1000})
        waiter = asyncio.ensure_future(ctl.admit("P0", 300))
        await clock.advance(5)
        assert ctl.state == WAKING
        budget.set_budget(0.001)  # operator lowers the budget below what is already spent
        assert budget.evaluate().capped
        await clock.advance(15)
        assert ctl.state == ASLEEP and host.live == [] and reasons(store) == ["cap"]
        assert isinstance(waiter.exception(), ApiError) and waiter.exception().code == "budget_cap_reached"

    run(go())


def test_p1_is_refused_at_the_cutoff_while_p0_continues():
    async def go():
        clock, _, _, _, ctl, budget = rig()
        ctl.wake()
        await clock.advance(10)
        await clock.advance(int(0.9 * H))
        assert budget.evaluate().stage == 85
        with pytest.raises(ApiError) as e:
            await ctl.admit("P1", 0, "k1")
        assert e.value.code == "budget_cap_reached"
        await ctl.admit("P0", 5)  # admin continues
        assert ctl.state == READY

    run(go())


def test_unknown_rate_never_serves_and_its_seconds_are_charged_at_the_maximum_rate():
    async def go():
        clock, store, _, host, ctl, budget = rig(rate=None, host_kw={"terminate_failures": 3})
        ctl.wake()
        await clock.advance(30)
        assert ctl.state == ASLEEP and host.live == [] and reasons(store) == ["failed"]
        row = store.conn.execute("SELECT rate_usd_h, ended_at - started_at AS s FROM wakes").fetchone()
        assert row["rate_usd_h"] is None and row["s"] == 7  # create to confirmed terminate: 1 + 2 + 4 s of backoff
        assert math.isclose(budget.snapshot().estimate_usd, 7 * 1.0 / H)  # max_usd_h is 1.0 in this rig

    run(go())


def test_the_meter_is_evaluated_at_sleep():
    async def go():
        clock, store, _, _, ctl, budget = rig()
        crossed = []
        budget.on_stage = crossed.append
        ctl.wake()
        await clock.advance(10)
        await clock.advance(int(0.75 * H))  # no tick running: nothing evaluated yet
        assert crossed == []
        await ctl.sleep("cli")
        assert [c.stage for c in crossed] == [70]

    run(go())


def test_a_recorded_rate_of_zero_is_not_trusted_and_is_charged_at_the_maximum_rate():
    clock, store, ledger, _, _, budget = rig(rate=1.0)
    wid = ledger.start("cli", None, "P0")
    ledger.set_pod(wid, "pod", 0.0)
    clock.wall_start = NOV10  # open row counted up to now
    store.conn.execute("UPDATE wakes SET started_at = ? - 3600, ended_at = ?", (NOV10, NOV10))
    assert math.isclose(budget.snapshot().estimate_usd, 1.0)  # one hour at max_usd_h (1.0), not $0

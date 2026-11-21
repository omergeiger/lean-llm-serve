import asyncio

import pytest

from conftest import run
from lean_llm_serve.auth import Identity
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.errors import ApiError
from lean_llm_serve.scheduler import Scheduler, SchedulerConfig


def p0(name="admin"):
    return Identity(name, "P0", name)


def p1(name):
    return Identity(name, "P1", name)


def sched(**kw):
    clock = FakeClock()
    return Scheduler(SchedulerConfig(**kw), clock), clock


def start(s, ident, job=None):
    return asyncio.ensure_future(s.submit(job, ident))


async def settle(clock):
    await clock.advance(0)


def test_free_slot_grants_immediately_and_release_is_idempotent():
    async def go():
        s, clock = sched()
        lease = await s.submit("job", p0())
        assert lease.queue_wait_ms == 0 and s.stats()["running"] == 1
        lease.release()
        lease.release()
        assert s.stats()["running"] == 0

    run(go())


def test_lease_context_manager_releases():
    async def go():
        s, _ = sched()
        async with await s.submit(None, p1("a")):
            assert s.stats()["running_p1"] == 1
        assert s.stats() == {"running": 0, "running_p1": 0, "queued_p0": 0, "queued_p1": 0}

    run(go())


def test_p0_always_first_and_fifo_among_p0():
    async def go():
        s, clock = sched(slots=2, p1_max_slots=1)
        h1, h2 = await s.submit(None, p0("h1")), await s.submit(None, p0("h2"))
        order = []

        async def waiter(tag, ident):
            lease = await s.submit(None, ident)
            order.append(tag)
            return lease

        t_p1 = asyncio.ensure_future(waiter("p1", p1("g")))
        await settle(clock)
        t_a = asyncio.ensure_future(waiter("p0-a", p0("a")))
        await settle(clock)
        t_b = asyncio.ensure_future(waiter("p0-b", p0("b")))
        await settle(clock)
        assert order == []
        h1.release()
        await settle(clock)
        assert order == ["p0-a"]
        h2.release()
        await settle(clock)
        assert order == ["p0-a", "p0-b"]  # still ahead of the older P1
        (await t_a).release()
        await settle(clock)
        assert order == ["p0-a", "p0-b", "p1"]
        for t in (t_p1, t_a, t_b):
            assert t.done()

    run(go())


def test_reserved_slot_p1_capped_and_p0_starts_at_once():
    async def go():
        s, clock = sched(slots=4, p1_max_slots=3)
        leases = [await s.submit(None, p1(k)) for k in "abc"]
        fourth = start(s, p1("d"))
        await settle(clock)
        assert not fourth.done()  # a slot is free but reserved for P0
        assert s.stats()["running"] == 3 and s.stats()["queued_p1"] == 1
        admin = await asyncio.wait_for(s.submit(None, p0()), 1)
        assert admin.queue_wait_ms == 0 and s.stats()["running"] == 4
        fourth.cancel()
        for lease in leases:
            lease.release()

    run(go())


def test_p0_may_use_every_slot():
    async def go():
        s, _ = sched(slots=4, p1_max_slots=3)
        for i in range(4):
            await s.submit(None, p0(f"k{i}"))
        assert s.stats()["running"] == 4

    run(go())


def test_p1_per_key_fairness_skips_busy_keys():
    async def go():
        s, clock = sched(slots=3, p1_max_slots=2)
        a1, b1 = await s.submit(None, p1("a")), await s.submit(None, p1("b"))
        a2, a3, b2 = start(s, p1("a")), start(s, p1("a")), start(s, p1("b"))
        await settle(clock)
        assert not (a2.done() or a3.done() or b2.done())
        b1.release()  # key b is free; older a2/a3 belong to busy key a
        await settle(clock)
        assert b2.done() and not a2.done() and not a3.done()
        a1.release()
        await settle(clock)
        assert a2.done() and not a3.done()  # oldest of key a, one at a time

    run(go())


def test_p1_queue_full_rejected_immediately_with_retry_after():
    async def go():
        s, clock = sched(slots=2, p1_max_slots=1, p1_max_depth=1, avg_gen_s_default=15)
        await s.submit(None, p1("a"))
        queued = start(s, p1("a"))
        await settle(clock)
        with pytest.raises(ApiError) as ei:
            await s.submit(None, p1("b"))
        assert ei.value.code == "queue_full" and ei.value.status == 429
        assert ei.value.retry_after_s == 15  # ceil((0 + 1 ahead + 1) * 15 / 2)
        assert s.stats()["queued_p1"] == 1
        queued.cancel()

    run(go())


def test_p0_queue_full_and_retry_after_clamped():
    async def go():
        s, clock = sched(slots=2, p1_max_slots=1, p0_max_depth=1, avg_gen_s_default=1)
        await s.submit(None, p0("a"))
        await s.submit(None, p0("b"))
        queued = start(s, p0("c"))
        await settle(clock)
        with pytest.raises(ApiError) as ei:
            await s.submit(None, p0("d"))
        assert ei.value.code == "queue_full" and ei.value.retry_after_s == 5  # clamp floor
        queued.cancel()

    run(go())


@pytest.mark.parametrize("tier,limit", [("P1", 120), ("P0", 300)])
def test_wait_timeout_per_tier_with_fake_clock(tier, limit):
    async def go():
        s, clock = sched(slots=2, p1_max_slots=1)
        ident = (lambda n: p1(n)) if tier == "P1" else (lambda n: p0(n))
        if tier == "P1":
            await s.submit(None, p1("a"))
        else:
            await s.submit(None, p0("a"))
            await s.submit(None, p0("b"))
        t = start(s, ident("a" if tier == "P1" else "c"))
        await clock.advance(limit - 1)
        assert not t.done()
        await clock.advance(2)
        with pytest.raises(ApiError) as ei:
            await t
        assert ei.value.code == "queue_wait_timeout" and ei.value.retry_after_s >= 5
        assert s.stats()[f"queued_{tier.lower()}"] == 0

    run(go())


def test_queue_wait_ms_reflects_fake_clock():
    async def go():
        s, clock = sched(slots=2, p1_max_slots=1)
        h = await s.submit(None, p1("a"))
        t = start(s, p1("a"))
        await clock.advance(30)
        h.release()
        lease = await t
        assert lease.queue_wait_ms == 30_000

    run(go())


def test_cancelled_queued_request_leaves_queue():
    async def go():
        s, clock = sched(slots=2, p1_max_slots=1)
        await s.submit(None, p1("a"))
        t = start(s, p1("a"))
        await settle(clock)
        assert s.stats()["queued_p1"] == 1
        t.cancel()
        await settle(clock)
        assert s.stats()["queued_p1"] == 0

    run(go())


def test_release_frees_slot_for_next_waiter():
    async def go():
        s, clock = sched(slots=2, p1_max_slots=1)
        a = await s.submit(None, p1("a"))
        t = start(s, p1("b"))
        await settle(clock)
        assert not t.done()
        a.release()  # e.g. client disconnect mid-generation
        await settle(clock)
        assert t.done() and s.stats()["running"] == 1
        (await t).release()
        assert s.stats()["running"] == 0

    run(go())


def test_cancel_racing_with_grant_does_not_leak_a_slot():
    async def go():
        s, clock = sched(slots=2, p1_max_slots=1)
        a = await s.submit(None, p1("a"))
        t = start(s, p1("b"))
        await settle(clock)
        a.release()  # grants to t synchronously ...
        t.cancel()  # ... and the submitter is cancelled before it resumes
        await settle(clock)
        assert s.stats()["running"] == 0 and s.stats()["running_p1"] == 0
        assert (await s.submit(None, p1("b"))).queue_wait_ms == 0

    run(go())


def test_fr18_p0_burst_never_interrupts_running_requests():
    """FR-18: 3 P1 running plus a P0 in the reserved slot; a P0 burst waits, nothing running is cancelled."""
    script = ["a", "b", "c", "d"]

    async def go():
        s, clock = sched(slots=4, p1_max_slots=3)
        started, outputs, tasks, gates = [], {}, {}, {}

        async def worker(tag, ident):
            lease = await s.submit(None, ident)
            started.append(tag)
            out = outputs.setdefault(tag, [])
            out.extend(script[:2])
            await gates[tag].wait()  # mid-generation: this is where a preemptive scheduler would cut in
            out.extend(script[2:])
            lease.release()
            return tag

        def launch(tag, ident):
            gates[tag] = asyncio.Event()
            tasks[tag] = asyncio.ensure_future(worker(tag, ident))

        for i in range(3):
            launch(f"p1-{i}", p1(f"g{i}"))
        launch("p0-run", p0("admin"))
        await settle(clock)
        running = ["p1-0", "p1-1", "p1-2", "p0-run"]
        assert started == running and s.stats()["running"] == 4

        for i in range(3):  # the burst
            launch(f"p0-q{i}", p0(f"q{i}"))
        await settle(clock)
        assert started == running and s.stats()["queued_p0"] == 3
        assert not any(tasks[t].done() for t in running)

        for n, tag in enumerate(running[:3]):  # slots free one at a time; one queued P0 starts per freed slot
            gates[tag].set()
            await settle(clock)
            assert tasks[tag].done() and not tasks[tag].cancelled()
            assert started[4:] == [f"p0-q{i}" for i in range(n + 1)]
            assert not any(tasks[t].done() for t in running[n + 1 :])  # the others are untouched
        for tag in list(gates):
            gates[tag].set()
        await settle(clock)
        results = await asyncio.gather(*tasks.values())
        assert sorted(results) == sorted(tasks)
        assert all(out == script for out in outputs.values()) and len(outputs) == 7
        assert s.stats() == {"running": 0, "running_p1": 0, "queued_p0": 0, "queued_p1": 0}

    run(go())


def test_close_fails_queued_with_retry_after_refuses_new_and_leaves_running():
    """AD-56: shutdown fails queued requests with a retriable error; running requests keep their slot."""

    async def go():
        sched = Scheduler(SchedulerConfig(slots=1, p1_max_slots=1), FakeClock())
        running = await sched.submit("run", Identity(key_id="a", tier="P0", name="a"))
        queued = asyncio.ensure_future(sched.submit("wait", Identity(key_id="b", tier="P0", name="b")))
        await asyncio.sleep(0)
        assert sched.close() == 1
        with pytest.raises(ApiError) as ei:
            await queued
        assert ei.value.code == "queue_wait_timeout" and ei.value.retry_after_s >= 5
        with pytest.raises(ApiError):  # new arrivals are refused too
            await sched.submit("late", Identity(key_id="c", tier="P1", name="c"))
        assert sched.stats() == {"running": 1, "running_p1": 0, "queued_p0": 0, "queued_p1": 0}
        running.release()
        assert sched.stats()["running"] == 0

    asyncio.run(go())


def test_close_fails_both_tiers_with_503_retry_after_30_and_leaks_no_tasks():
    """AD-56: every queued request, P0 and P1, gets the explicit retriable 503 queue_wait_timeout, retry-after 30."""

    async def go():
        s, clock = sched(slots=1, p1_max_slots=1)
        running = await s.submit("run", p0("held"))
        queued = [start(s, p0("a")), start(s, p1("b")), start(s, p1("c"))]
        await settle(clock)
        assert s.stats()["queued_p0"] == 1 and s.stats()["queued_p1"] == 2
        assert s.close() == 3
        results = await asyncio.gather(*queued, return_exceptions=True)
        for err in results:
            assert isinstance(err, ApiError)
            assert (err.code, err.status, err.retry_after_s) == ("queue_wait_timeout", 503, 30)
            assert err.headers()["Retry-After"] == "30"
        await settle(clock)
        leaked = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        assert leaked == []  # expiry timers are cancelled, no submit task left behind
        assert s.stats() == {"running": 1, "running_p1": 0, "queued_p0": 0, "queued_p1": 0}
        assert s.close() == 0  # idempotent
        running.release()

    run(go())

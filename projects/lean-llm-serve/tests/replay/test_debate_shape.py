"""Replay: a multi-persona debate app (SM-1, FR-4).

Use case: several personas speak in short turns, each turn one request carrying the transcript so far;
two invited users run debates at the same time while the owner's own agent also calls. Checks priority
order (P0 ahead of P1), per-key fairness between P1 keys, and no leaked slots or quota.
"""

from __future__ import annotations

import asyncio

from conftest import run
from lean_llm_serve.clock import FakeClock

from .common import RecEngine, assert_idle, build, chat, client_for, until

SLOTS = {"ENGINE_SLOTS": "2", "P1_MAX_SLOTS": "1"}
KEYS = {"owner": ("P0", {}), "alice": ("P1", {}), "bob": ("P1", {})}


def test_p0_goes_ahead_of_older_queued_p1():
    async def go():
        clock, engine = FakeClock(), RecEngine()
        app, s, _ = build(engine, clock, KEYS, **SLOTS)
        sched = app.state.scheduler
        async with client_for(app) as c:
            t = {"a1": chat(c, s["alice"], "a1"), "o1": chat(c, s["owner"], "o1")}
            await until(lambda: sorted(engine.started) == ["a1", "o1"])  # both slots busy
            t["a2"] = chat(c, s["alice"], "a2")  # older P1 turn waits
            t["b1"] = chat(c, s["bob"], "b1")
            await until(lambda: sched.stats()["queued_p1"] == 2)
            t["o2"] = chat(c, s["owner"], "o2")  # newer P0 call queues behind nothing but busy slots
            await until(lambda: sched.stats()["queued_p0"] == 1)
            engine.gate("o1").set()  # one slot frees: P0 takes it, not the older P1 turns
            await until(lambda: "o2" in engine.started)
            assert engine.started[2] == "o2" and sched.stats()["queued_p1"] == 2
            for tag in ("o2", "a1"):
                engine.gate(tag).set()
            await until(lambda: len(engine.started) == 4)
            assert engine.started[3] == "a2"  # then the oldest eligible P1 turn
            for tag in ("a2", "b1"):
                engine.gate(tag).set()
            done = {k: await v for k, v in t.items()}
        assert all(r.status_code == 200 for r in done.values())
        assert done["o2"].headers["x-lls-tier"] == "P0" and done["a2"].headers["x-lls-tier"] == "P1"
        assert_idle(app)

    run(go())


def test_one_key_cannot_take_every_p1_slot_while_another_waits():
    async def go():
        clock, engine = FakeClock(), RecEngine()
        app, s, _ = build(engine, clock, KEYS, ENGINE_SLOTS="3", P1_MAX_SLOTS="2")
        sched = app.state.scheduler
        async with client_for(app) as c:
            tasks = [chat(c, s["alice"], "a1")]  # Alice's debate: three personas speak at once
            await until(lambda: engine.started == ["a1"])
            tasks += [chat(c, s["alice"], "a2"), chat(c, s["alice"], "a3")]
            await until(lambda: sched.stats()["queued_p1"] == 2)  # a free P1 slot exists, but Alice is busy
            assert sched.stats()["running_p1"] == 1
            tasks.append(chat(c, s["bob"], "b1"))  # Bob arrives later and takes the free slot at once
            await until(lambda: "b1" in engine.started)
            assert engine.started == ["a1", "b1"]
            engine.gate("a1").set()
            await until(lambda: len(engine.started) == 3)
            assert engine.started[2] == "a2"  # then Alice's oldest, one at a time
            for tag in ("b1", "a2", "a3"):
                engine.gate(tag).set()
            res = await asyncio.gather(*tasks)
        assert [r.status_code for r in res] == [200] * 4
        assert engine.started == ["a1", "b1", "a2", "a3"]
        assert_idle(app)

    run(go())


def test_no_quota_leak_across_a_debate_with_cancelled_and_timed_out_turns():
    async def go():
        clock, engine = FakeClock(), RecEngine()
        app, s, ids = build(engine, clock, KEYS, **SLOTS)
        async with client_for(app) as c:
            first = chat(c, s["alice"], "a1")
            await until(lambda: engine.started == ["a1"])
            gone = chat(c, s["alice"], "a2")  # the client gives up on this turn while it waits
            late = chat(c, s["alice"], "a3")  # this one waits past P1_MAX_WAIT_S
            await until(lambda: app.state.scheduler.stats()["queued_p1"] == 2)
            gone.cancel()
            await asyncio.sleep(0.01)
            await clock.advance(121)
            assert (await late).status_code == 503
            engine.gate("a1").set()
            r1 = await first
        assert r1.status_code == 200
        # Only the turn that generated is charged; the cancelled and timed-out turns were refunded.
        assert app.state.limits.tokens_used(ids["alice"]) == r1.json()["usage"]["total_tokens"]
        assert engine.started == ["a1"]
        assert_idle(app)

    run(go())

"""NFR-2 / SM-3: P0 always starts before any P1 that was already waiting, under a mixed arrival load.

Scheduler plus MockEngine in-process, real clock, no network. 20 seeded trials. Fast (a few seconds), so it
also runs in the default suite.
"""

import asyncio
import random

import pytest

from conftest import make_settings
from lean_llm_serve.auth import Identity
from lean_llm_serve.clock import RealClock
from lean_llm_serve.engine.base import ChatRequest
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.errors import ApiError
from lean_llm_serve.scheduler import Scheduler, SchedulerConfig

pytestmark = pytest.mark.load
TRIALS = 20
DOCUMENTED_ERRORS = {"queue_full", "queue_wait_timeout"}


class LoggingScheduler(Scheduler):
    """Counts arrivals and grants on one event clock so the test can compare 'arrived before' with 'started before'."""

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.events = 0
        self.arrival: dict[str, int] = {}
        self.grant: dict[str, int] = {}
        self.tier: dict[str, str] = {}

    def note_arrival(self, name: str, tier: str) -> None:
        self.events += 1
        self.arrival[name] = self.events
        self.tier[name] = tier

    def _grant(self, w) -> None:
        if not w.future.done():
            self.events += 1
            self.grant[w.job] = self.events
        super()._grant(w)


def ident(name: str, tier: str) -> Identity:
    return Identity(key_id=name, tier=tier, name=name)  # type: ignore[arg-type]


async def one_trial(seed: int) -> tuple[LoggingScheduler, dict[str, str]]:
    rng = random.Random(seed)
    cfg = SchedulerConfig.from_settings(make_settings(P1_MAX_DEPTH="60", P0_MAX_DEPTH="60"))
    sched = LoggingScheduler(cfg, RealClock())
    engine = MockEngine(tokens_per_s=5000)
    release = asyncio.Event()
    outcome: dict[str, str] = {}

    async def job(name: str, tier: str, hold: bool = False) -> None:
        sched.note_arrival(name, tier)
        try:
            lease = await sched.submit(name, ident(name, tier))
        except ApiError as exc:
            outcome[name] = exc.code
            assert exc.code in DOCUMENTED_ERRORS
            return
        async with lease:
            if hold:
                await release.wait()
            req = ChatRequest(model="m", messages=[{"role": "user", "content": name}], max_tokens=64)
            await engine.chat(req, None)
        outcome[name] = "ok"

    tasks = [asyncio.ensure_future(job(f"h{i}", "P1", hold=True)) for i in range(3)]
    tasks.append(asyncio.ensure_future(job("h3", "P0", hold=True)))
    await asyncio.sleep(0)  # the engine is full
    assert sched.stats()["running"] == 4
    for i in range(50):
        tasks.append(asyncio.ensure_future(job(f"q{i}", "P1")))
    await asyncio.sleep(0)
    assert sched.stats()["queued_p1"] == 50
    extra_p1 = 0
    for i in range(40):  # P0 requests interleaved with more P1 arrivals while the engine is still full
        if rng.random() < 0.6 or extra_p1 >= 8:
            tasks.append(asyncio.ensure_future(job(f"p0-{i}", "P0")))
        else:
            extra_p1 += 1
            tasks.append(asyncio.ensure_future(job(f"x{i}", "P1")))
        await asyncio.sleep(rng.random() * 0.0005)
    release.set()
    await asyncio.wait_for(asyncio.gather(*tasks), timeout=30)
    return sched, outcome


def test_p0_starts_before_every_earlier_waiting_p1_over_20_trials():
    p0_total = 0
    for seed in range(TRIALS):
        sched, outcome = asyncio.run(one_trial(seed))
        names = list(sched.arrival)
        assert set(outcome) == set(names), "a request was lost"  # every request ended ok or a documented error
        assert all(v == "ok" for v in outcome.values())
        p0s = [n for n in names if sched.tier[n] == "P0" and n in sched.grant]
        p1s = [n for n in names if sched.tier[n] == "P1" and n in sched.grant]
        for p in p0s:
            for q in p1s:
                still_waiting = sched.grant[q] > sched.arrival[p]  # q had not started when p arrived
                if still_waiting:
                    assert sched.grant[p] < sched.grant[q], f"seed {seed}: {q} started before {p}"
        p0_total += len(p0s)
    assert p0_total > 300

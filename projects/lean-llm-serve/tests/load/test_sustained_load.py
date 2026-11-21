"""NFR-5: 4 requests in flight and at least 100 queued with no errors and no memory growth under sustained load.

Run: LLS_LOAD_SECONDS=20 .venv/bin/python -m pytest -m load tests/load/test_sustained_load.py   (default 20 s; qa runs 600 once)
AD-55: the queue depths are raised by configuration (P0 20 + P1 120); the FR-15 defaults stay unchanged.
MockEngine in-process, real clock, no network. Marked `slow`: excluded from the default `pytest` run.
"""

import asyncio
import gc
import os
import tracemalloc

import httpx
import pytest

from conftest import make_settings
from lean_llm_serve.app import create_app
from lean_llm_serve.engine.mock import MockEngine

pytestmark = [pytest.mark.load, pytest.mark.slow]
SECONDS = float(os.environ.get("LLS_LOAD_SECONDS", "20"))
P1_CLIENTS = 110  # closed loop: each client resubmits as soon as it is answered, so about 106 stay queued
P0_CLIENTS = 4
MEMORY_MARGIN = 5 * 1024 * 1024
BODY = {"messages": [{"role": "user", "content": "hello there"}], "max_tokens": 32}


def test_sustained_100_queued_4_in_flight_no_errors_no_memory_growth():
    settings = make_settings(
        ENGINE_SLOTS="4",
        P1_MAX_SLOTS="3",
        P0_MAX_DEPTH="20",
        P1_MAX_DEPTH="120",
        P1_REQUESTS_PER_MIN="1000000",
        P1_TOKENS_PER_DAY="1000000000",
    )
    app = create_app(settings, engine=MockEngine(tokens_per_s=500))  # about 10-50 ms per request
    sched = app.state.scheduler
    statuses: dict[int, int] = {}
    peak = {"running": 0}
    queued_samples: list[int] = []
    memory: list[int] = []

    async def client(c: httpx.AsyncClient, name: str, think_s: float, stop: asyncio.Event) -> None:
        while not stop.is_set():
            r = await c.post("/v1/chat/completions", json=BODY, headers={"Authorization": f"Bearer {name}"})
            statuses[r.status_code] = statuses.get(r.status_code, 0) + 1
            if think_s:
                await asyncio.sleep(think_s)

    async def monitor(stop: asyncio.Event, started: float) -> None:
        warm = SECONDS * 0.2
        due = [warm + k * (SECONDS * 0.8) / 4 for k in range(4)]  # 4 samples after warm-up; the 5th is taken at the end
        loop = asyncio.get_running_loop()
        while not stop.is_set():
            st = sched.stats()
            peak["running"] = max(peak["running"], st["running"])
            t = loop.time() - started
            if t >= warm:
                queued_samples.append(st["queued_p0"] + st["queued_p1"])
            if due and t >= due[0]:
                due.pop(0)
                gc.collect()
                memory.append(tracemalloc.get_traced_memory()[0])
            await asyncio.sleep(0.01)

    async def go() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            started = loop.time()
            tasks = [asyncio.ensure_future(client(c, f"p1:u{i}", 0, stop)) for i in range(P1_CLIENTS)]
            tasks += [asyncio.ensure_future(client(c, f"p0:a{i}", 0.05, stop)) for i in range(P0_CLIENTS)]
            mon = asyncio.ensure_future(monitor(stop, started))
            await asyncio.sleep(SECONDS)
            stop.set()
            gc.collect()
            memory.append(tracemalloc.get_traced_memory()[0])  # last sample, taken at the end of the run
            await asyncio.gather(*tasks, mon)

    tracemalloc.start()
    try:
        asyncio.run(go())
    finally:
        tracemalloc.stop()

    total = sum(statuses.values())
    print(
        f"\nsustained load: {SECONDS:g}s, {total} requests, statuses={statuses}, peak_running={peak['running']}, "
        f"queued min/max={min(queued_samples)}/{max(queued_samples)}, memory={[m // 1024 for m in memory]} KiB"
    )
    assert total > 100
    assert set(statuses) == {200}, f"error responses: {statuses}"
    assert peak["running"] == 4
    assert min(queued_samples) >= 100, f"queue fell to {min(queued_samples)}"
    assert len(memory) >= 5
    first, last = memory[0], memory[-1]
    assert last - first <= MEMORY_MARGIN, f"memory grew {(last - first) // 1024} KiB: {memory}"
    rising = all(b > a for a, b in zip(memory[-5:], memory[-4:], strict=False))
    assert not (rising and last - first > MEMORY_MARGIN // 5), f"memory strictly rising: {memory}"

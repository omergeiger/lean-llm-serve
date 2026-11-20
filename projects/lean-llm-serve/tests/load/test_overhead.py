"""NFR-1 (service overhead p95 <= 50 ms at 20 concurrent) and NFR-11 (100 keys), mock engine, in-process ASGI."""

import asyncio
import time

import httpx
import pytest

from conftest import bearer, keys_app

pytestmark = pytest.mark.load
BODY = {"messages": [{"role": "user", "content": "hello there"}], "max_tokens": 8}


def test_overhead_p95_with_100_keys_at_20_concurrent():
    app, ks, _ = keys_app(MAX_INVITED_KEYS="100", P1_REQUESTS_PER_MIN="1000", ENGINE_SLOTS="64", P1_MAX_SLOTS="63")
    secrets_ = [ks.create(f"user{i}", "P1")[1] for i in range(100)]
    latencies: list[float] = []

    async def worker(c: httpx.AsyncClient, start: int) -> None:
        for j in range(10):
            secret = secrets_[(start + j * 20) % 100]
            t0 = time.perf_counter()
            r = await c.post("/v1/chat/completions", json=BODY, headers=bearer(secret))
            latencies.append(time.perf_counter() - t0)
            assert r.status_code == 200

    async def go() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            await asyncio.gather(*(worker(c, i) for i in range(20)))

    asyncio.run(go())
    latencies.sort()
    p95 = latencies[int(len(latencies) * 0.95) - 1]
    assert len(latencies) == 200
    assert p95 <= 0.050, f"p95 overhead {p95 * 1000:.1f} ms"

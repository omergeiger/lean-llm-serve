"""Asleep and warming through the HTTP API (FR-26, FR-8 model_warming), MockHost + fake clock, one event loop."""

import asyncio

import httpx

from conftest import P0, make_settings, p1
from lean_llm_serve.app import create_app
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.enginehost.lifecycle import HostConfig, HostController
from lean_llm_serve.enginehost.mock import MockHost

BODY = {"messages": [{"role": "user", "content": "hello there"}], "max_tokens": 8}


def rig(ready_after_s=60.0):
    clock = FakeClock()
    host = MockHost(clock, ready_after_s=ready_after_s)
    engine = MockEngine(clock=clock)
    tokenized = []
    real = engine.tokenize

    async def spy(messages):
        tokenized.append(1)
        return await real(messages)

    engine.tokenize = spy
    ctl = HostController(host, engine, clock, HostConfig("test-1"))
    app = create_app(make_settings(), engine=engine, clock=clock, host=ctl)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    return clock, host, ctl, client, tokenized


def run(coro):
    return asyncio.run(coro)


def test_p1_while_asleep_gets_503_model_warming_and_triggers_one_wake():
    async def go():
        clock, host, ctl, c, _ = rig()
        r = await c.post("/v1/chat/completions", json=BODY, headers=p1("a"))
        assert r.status_code == 503 and r.json()["error"]["code"] == "model_warming"
        assert int(r.headers["Retry-After"]) >= 5 and r.json()["error"]["retry_after_s"] == int(r.headers["Retry-After"])
        r2 = await c.post("/v1/chat/completions", json=BODY, headers=p1("b"))
        assert r2.json()["error"]["code"] == "model_warming"
        await clock.advance(1)
        assert sum(call[0] == "create" for call in host.calls) == 1
        assert (await c.get("/readyz")).json() == {"status": "ok", "engine": "waking", "budget_warn": False}
        await clock.advance(70)
        assert (await c.get("/readyz")).json()["engine"] == "ready"
        ok = await c.post("/v1/chat/completions", json=BODY, headers=p1("a"))
        assert ok.status_code == 200

    run(go())


def test_p0_while_asleep_waits_for_the_wake_then_succeeds():
    async def go():
        clock, host, ctl, c, _ = rig()
        task = asyncio.ensure_future(c.post("/v1/chat/completions", json=BODY, headers=P0))
        await clock.advance(30)
        assert not task.done() and ctl.state == "waking"
        await clock.advance(40)
        r = await task
        assert r.status_code == 200 and r.headers["x-lls-tier"] == "P0"

    run(go())


def test_p0_still_warming_at_its_wait_limit_gets_model_warming():
    async def go():
        clock, host, ctl, c, _ = rig(ready_after_s=10_000)
        task = asyncio.ensure_future(c.post("/v1/chat/completions", json=BODY, headers=P0))
        await clock.advance(301)
        r = await task
        assert r.status_code == 503 and r.json()["error"]["code"] == "model_warming"

    run(go())


def test_token_counting_while_asleep_never_wakes_the_gpu():
    async def go():
        clock, host, ctl, c, tokenized = rig()
        big = {"messages": [{"role": "user", "content": "x" * 30_000}], "max_tokens": 8}  # chars/3 = 10000 > 6144
        r = await c.post("/v1/chat/completions", json=big, headers=P0)
        assert r.status_code == 413  # rejected on the estimate (FR-7 request_too_large)
        await clock.advance(5)
        assert host.calls == [] and ctl.state == "asleep" and tokenized == []

    run(go())


def test_wake_failure_is_reported_to_a_waiting_p0_as_model_warming_60():
    async def go():
        from lean_llm_serve.enginehost.base import HostError

        clock, host, ctl, c, _ = rig()
        host.create_failures = [HostError("no_capacity")] * 3
        task = asyncio.ensure_future(c.post("/v1/chat/completions", json=BODY, headers=P0))
        await clock.advance(200)
        r = await task
        assert r.status_code == 503 and r.json()["error"]["retry_after_s"] == 60 and host.live == []

    run(go())


def test_rate_limited_key_costs_no_tokenize_call_while_ready():
    async def go():
        clock, host, ctl, c, tokenized = rig()
        ctl.wake()
        await clock.advance(70)
        assert ctl.state == "ready"
        key = p1("greedy")
        codes = [(await c.post("/v1/chat/completions", json=BODY, headers=key)).status_code for _ in range(10)]
        assert codes == [200] * 10  # P1_REQUESTS_PER_MIN default 10
        before = len(tokenized)
        r = await c.post("/v1/chat/completions", json=BODY, headers=key)
        assert r.json()["error"]["code"] == "rate_limit_exceeded" and len(tokenized) == before

    run(go())


def test_reconcile_runs_in_the_background_and_does_not_block_startup():
    async def go():
        clock, host, ctl, c, _ = rig()
        host.add_foreign("lls-test-1-aabbccdd")
        host.terminate_failures = 10**6  # the provider refuses to terminate
        app = c._transport.app
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0)  # startup completed even though reaping can never finish
            assert len(host.live) == 1
        assert len(host.live) == 1  # shutdown cancelled the reaper instead of hanging

    run(go())


def test_p1_over_its_wakes_per_day_gets_429_rate_limit_exceeded_and_p0_is_exempt():
    async def go():
        clock, host, ctl, c, _ = rig(ready_after_s=10)
        ctl.cfg = HostConfig("test-1", p1_wakes_per_key_per_day=1, idle_s=60)
        r = await c.post("/v1/chat/completions", json=BODY, headers=p1("a"))
        assert r.json()["error"]["code"] == "model_warming"
        await clock.advance(30)
        assert (await c.post("/v1/chat/completions", json=BODY, headers=p1("a"))).status_code == 200  # awake: free
        await clock.advance(200)
        assert ctl.state == "asleep"
        r = await c.post("/v1/chat/completions", json=BODY, headers=p1("a"))
        assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limit_exceeded"
        assert int(r.headers["Retry-After"]) > 0 and sum(call[0] == "create" for call in host.calls) == 1
        ok = asyncio.ensure_future(c.post("/v1/chat/completions", json=BODY, headers=P0))
        await clock.advance(30)
        assert (await ok).status_code == 200  # admin wakes without limits

    run(go())

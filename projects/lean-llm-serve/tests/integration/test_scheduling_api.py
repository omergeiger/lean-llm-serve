"""Scheduler behavior through the HTTP API, in one event loop, with gate engines and a fake clock."""

import asyncio
import json

import httpx
import pytest

from conftest import P0, make_settings, p1, run
from lean_llm_serve.app import create_app
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.engine.base import Delta, Usage
from lean_llm_serve.engine.mock import MockEngine

BODY = {"messages": [{"role": "user", "content": "hi"}]}


class GateEngine(MockEngine):
    """Blocks every request until `gate` is set."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.gate = asyncio.Event()
        self.started = 0

    async def chat_stream(self, req, deadline):
        self.started += 1
        await self.gate.wait()
        async for d in super().chat_stream(req, deadline):
            yield d


class HangEngine(MockEngine):
    """Streams one token, then hangs until cancelled."""

    closed = False

    async def chat_stream(self, req, deadline):
        try:
            yield Delta(text="first")
            await asyncio.Event().wait()
            yield Delta(finish_reason="stop", usage=Usage(1, 1))
        finally:
            self.closed = True


def client_for(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t")


async def until(cond, tries=200):
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("condition not reached")


def small(**kw):
    return make_settings(ENGINE_SLOTS="2", P1_MAX_SLOTS="1", **kw)


def test_p1_queue_full_is_429_with_retry_after_and_p0_still_starts_at_once():
    async def go():
        engine = GateEngine()
        app = create_app(small(P1_MAX_DEPTH="1"), engine=engine)
        stats = app.state.scheduler.stats
        async with client_for(app) as c:
            r1 = asyncio.create_task(c.post("/v1/chat/completions", json=BODY, headers=p1("a")))
            await until(lambda: engine.started == 1)
            r2 = asyncio.create_task(c.post("/v1/chat/completions", json=BODY, headers=p1("a")))
            await until(lambda: stats()["queued_p1"] == 1)
            r3 = await c.post("/v1/chat/completions", json=BODY, headers=p1("b"))
            assert r3.status_code == 429 and r3.json()["error"]["code"] == "queue_full"
            assert int(r3.headers["retry-after"]) >= 5
            # The free slot is reserved for P0: it starts immediately although P1 is queued.
            r4 = asyncio.create_task(c.post("/v1/chat/completions", json=BODY, headers=P0))
            await until(lambda: engine.started == 2)
            engine.gate.set()
            done = await asyncio.gather(r1, r2, r4)
            assert [r.status_code for r in done] == [200, 200, 200]
            assert done[2].headers["x-lls-queue-wait-ms"] == "0"
            assert done[1].headers["x-lls-tier"] == "P1"
        assert stats() == {"running": 0, "running_p1": 0, "queued_p0": 0, "queued_p1": 0}

    run(go())


def test_p1_wait_timeout_returns_503_with_retry_after_using_fake_clock():
    async def go():
        clock, engine = FakeClock(), GateEngine()
        app = create_app(small(), engine=engine, clock=clock)
        async with client_for(app) as c:
            r1 = asyncio.create_task(c.post("/v1/chat/completions", json=BODY, headers=p1("a")))
            await until(lambda: engine.started == 1)
            r2 = asyncio.create_task(c.post("/v1/chat/completions", json=BODY, headers=p1("a")))
            await until(lambda: app.state.scheduler.stats()["queued_p1"] == 1)
            await clock.advance(121)
            resp = await r2
            assert resp.status_code == 503 and resp.json()["error"]["code"] == "queue_wait_timeout"
            assert "retry-after" in resp.headers
            engine.gate.set()
            assert (await r1).status_code == 200

    run(go())


def test_client_may_shorten_total_time_and_deadline_is_enforced():
    async def go():
        clock = FakeClock()
        engine = MockEngine(clock=clock, tokens_per_s=1.0)  # one token per fake second
        app = create_app(make_settings(REQUEST_TIMEOUT_S="120"), engine=engine, clock=clock)
        async with client_for(app) as c:
            short = asyncio.create_task(c.post("/v1/chat/completions", json=BODY, headers={**P0, "x-lls-timeout-s": "2"}))
            await asyncio.sleep(0.05)
            await clock.advance(10)
            r = await short
            assert r.status_code == 504 and r.json()["error"]["code"] == "generation_timeout"
            # A longer client value cannot exceed the server's 120 s: 5-30 tokens finish in under 120 fake s.
            long_ = asyncio.create_task(c.post("/v1/chat/completions", json=BODY, headers={**P0, "x-lls-timeout-s": "99999"}))
            for _ in range(40):
                await asyncio.sleep(0.01)
                await clock.advance(1)
                if long_.done():
                    break
            assert (await long_).status_code == 200

    run(go())


def raw_post(app, token, payload):
    """Start a request at the ASGI level so a test can hang up on it. Returns (task, hang_up, sent)."""
    body = json.dumps(payload).encode()
    sent: list[dict] = []
    hang_up = asyncio.Event()
    state = {"body_sent": False}

    async def receive():
        if not state["body_sent"]:
            state["body_sent"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        await hang_up.wait()
        return {"type": "http.disconnect"}

    async def send(msg):
        sent.append(msg)

    # spec_version 2.3 is what uvicorn reports; Starlette then watches for disconnect itself.
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "root_path": "",
        "server": ("t", 80),
        "client": ("c", 1),
        "headers": [
            (b"authorization", f"Bearer {token}".encode()),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
    }
    return asyncio.create_task(app(scope, receive, send)), hang_up, sent


def test_stream_client_disconnect_frees_slot_and_closes_engine_stream():
    async def go():
        engine = HangEngine()
        app = create_app(small(), engine=engine)
        task, hang_up, sent = raw_post(app, "p1:guest", {**BODY, "stream": True})
        await until(lambda: any(m["type"] == "http.response.body" and b"first" in m.get("body", b"") for m in sent))
        assert app.state.scheduler.stats()["running"] == 1
        hang_up.set()
        await asyncio.wait_for(task, 2)
        assert app.state.scheduler.stats()["running"] == 0
        assert engine.closed

    run(go())


def test_json_client_disconnect_while_running_frees_slot():
    async def go():
        engine = GateEngine()
        app = create_app(small(), engine=engine)
        task, hang_up, _ = raw_post(app, "p0:admin", BODY)
        await until(lambda: engine.started == 1)
        assert app.state.scheduler.stats()["running"] == 1
        hang_up.set()
        await asyncio.wait_for(task, 2)
        assert app.state.scheduler.stats()["running"] == 0

    run(go())


@pytest.mark.parametrize("stream", [False, True])
def test_client_disconnect_while_queued_removes_it_and_next_request_runs(stream):
    async def go():
        engine = GateEngine()
        app = create_app(small(), engine=engine)
        stats = app.state.scheduler.stats
        running = asyncio.create_task(client_for(app).post("/v1/chat/completions", json=BODY, headers=p1("a")))
        await until(lambda: engine.started == 1)
        task, hang_up, _ = raw_post(app, "p1:a", {**BODY, "stream": stream})
        await until(lambda: stats()["queued_p1"] == 1)
        hang_up.set()
        await asyncio.wait_for(task, 2)
        assert stats()["queued_p1"] == 0 and stats()["running"] == 1
        engine.gate.set()
        assert (await running).status_code == 200
        assert stats()["running"] == 0

    run(go())


def test_many_queued_requests_all_complete_nfr5_smoke():
    """NFR-5 smoke: 4 in flight plus 20 queued (P0 depth limit) all finish; the full 100-queued load test is qa's."""

    async def go():
        engine = GateEngine()
        app = create_app(make_settings(), engine=engine)
        async with client_for(app) as c:
            tasks = [asyncio.create_task(c.post("/v1/chat/completions", json=BODY, headers=P0)) for _ in range(24)]
            await until(lambda: app.state.scheduler.stats() == {"running": 4, "running_p1": 0, "queued_p0": 20, "queued_p1": 0})
            engine.gate.set()
            results = await asyncio.gather(*tasks)
        assert all(r.status_code == 200 for r in results)

    run(go())

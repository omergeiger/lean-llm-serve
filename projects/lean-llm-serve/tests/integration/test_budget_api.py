"""Budget stage through the HTTP API and the service lifespan (design 3 step 5, 7.1; S17; S6)."""

import asyncio
import calendar
import os
import stat
import tempfile

import httpx

from conftest import P0, make_settings, p1
from lean_llm_serve.admin_socket import call
from lean_llm_serve.app import create_app
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.enginehost.lifecycle import HostConfig, HostController
from lean_llm_serve.enginehost.mock import MockHost

BODY = {"messages": [{"role": "user", "content": "hello there"}], "max_tokens": 8}
NOV10 = calendar.timegm((2026, 11, 10, 0, 0, 0))


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def test_static_engine_at_the_cap_refuses_both_tiers_with_retry_after_but_auth_comes_first():
    async def go():
        clock = FakeClock(wall_start=NOV10)
        # fixed monthly cost alone is already 150% of the budget
        app = create_app(make_settings(BUDGET_MONTHLY_USD="10", COST_FIXED_MONTHLY_USD="15"), engine=MockEngine(), clock=clock)
        async with client(app) as c:
            for headers in (P0, p1("a")):
                r = await c.post("/v1/chat/completions", json=BODY, headers=headers)
                assert r.status_code == 429 and r.json()["error"]["code"] == "budget_cap_reached"
                assert int(r.headers["Retry-After"]) == calendar.timegm((2026, 12, 1, 0, 0, 0)) - NOV10
            anon = await c.post("/v1/chat/completions", json=BODY)
            assert anon.status_code == 401 and "budget" not in anon.text  # unauthenticated callers never learn the cap state
            assert (await c.get("/healthz")).status_code == 200  # the gateway stays up
            assert (await c.get("/readyz")).json()["budget_warn"] is True
            usage = (await c.get("/admin/usage", headers=P0)).json()
            assert usage["budget"]["capped"] is True and usage["budget"]["pct"] == 150.0

    asyncio.run(go())


def test_p1_cutoff_refuses_p1_only_and_below_warn_nothing_is_flagged():
    async def go():
        clock = FakeClock(wall_start=NOV10)
        app = create_app(make_settings(BUDGET_MONTHLY_USD="10", COST_FIXED_MONTHLY_USD="8.6"), engine=MockEngine(), clock=clock)
        async with client(app) as c:
            r = await c.post("/v1/chat/completions", json=BODY, headers=p1("a"))
            assert r.status_code == 429 and r.json()["error"]["code"] == "budget_cap_reached"
            assert (await c.post("/v1/chat/completions", json=BODY, headers=P0)).status_code == 200
        clock2 = FakeClock(wall_start=NOV10)
        app2 = create_app(make_settings(BUDGET_MONTHLY_USD="10", COST_FIXED_MONTHLY_USD="1"), engine=MockEngine(), clock=clock2)
        async with client(app2) as c:
            assert (await c.post("/v1/chat/completions", json=BODY, headers=p1("a"))).status_code == 200
            assert (await c.get("/readyz")).json()["budget_warn"] is False

    asyncio.run(go())


def test_budget_set_in_the_same_store_lifts_the_cap_on_the_next_request():
    async def go():
        clock = FakeClock(wall_start=NOV10)
        app = create_app(make_settings(BUDGET_MONTHLY_USD="10", COST_FIXED_MONTHLY_USD="15"), engine=MockEngine(), clock=clock)
        async with client(app) as c:
            assert (await c.post("/v1/chat/completions", json=BODY, headers=P0)).status_code == 429
            app.state.budget.set_budget(50.0)
            assert (await c.post("/v1/chat/completions", json=BODY, headers=P0)).status_code == 200

    asyncio.run(go())


def test_request_wake_is_refused_at_the_cap_before_any_provider_call():
    async def go():
        clock = FakeClock(wall_start=NOV10)
        host = MockHost(clock)
        engine = MockEngine(clock=clock)
        ctl = HostController(host, engine, clock, HostConfig("test-1"))
        app = create_app(
            make_settings(BUDGET_MONTHLY_USD="10", COST_FIXED_MONTHLY_USD="10"), engine=engine, clock=clock, host=ctl
        )
        async with client(app) as c:
            r = await c.post("/v1/chat/completions", json=BODY, headers=P0)
            assert r.json()["error"]["code"] == "budget_cap_reached" and host.calls == []

    asyncio.run(go())


def test_lifespan_serves_the_admin_socket_audits_commands_closes_stale_wakes_and_removes_the_socket():
    async def go():
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="lls") as d:
            path = os.path.join(d, "admin.sock")
            clock = FakeClock(wall_start=NOV10)
            host = MockHost(clock, rate_usd_h=0.3)
            engine = MockEngine(clock=clock)
            ctl = HostController(host, engine, clock, HostConfig("test-1"))
            app = create_app(make_settings(), engine=engine, clock=clock, host=ctl, admin_socket=path)
            db = app.state.store.conn
            db.execute(
                "INSERT INTO wakes (started_at, cause, tier, pod_id, rate_usd_h) VALUES (?, 'cli', 'P0', 'old', 0.3)",
                (NOV10 - 100,),
            )  # left open by a process that died
            async with app.router.lifespan_context(app):
                await asyncio.sleep(0.05)
                assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
                assert db.execute("SELECT end_reason FROM wakes").fetchone()[0] == "lost"
                st = await asyncio.to_thread(call, path, "engine_status")
                assert st["ok"] and st["state"] == "asleep" and st["budget"]["stage"] == 0
                woke = await asyncio.to_thread(call, path, "engine_wake")
                assert woke["ok"] and woke["state"] == "waking"
                await clock.advance(10)
                assert ctl.state == "ready"
                slept = await asyncio.to_thread(call, path, "engine_sleep")
                assert slept["ok"] and slept["state"] == "asleep" and host.live == []
                assert (await asyncio.to_thread(call, path, "budget_reload"))["ok"]
            assert not os.path.exists(path)
            actions = [r[0] for r in db.execute("SELECT action FROM audit ORDER BY id")]
            assert actions == ["engine_status", "engine_wake", "engine_sleep", "budget_reload"]

    asyncio.run(go())


def test_a_failing_admin_socket_does_not_stop_the_gateway():
    async def go():
        app = create_app(make_settings(), engine=MockEngine(), admin_socket="/nonexistent-dir/x/admin.sock")
        async with app.router.lifespan_context(app):
            async with client(app) as c:
                assert (await c.get("/healthz")).status_code == 200

    asyncio.run(go())


def test_a_request_queued_across_the_cap_gets_budget_cap_reached_and_never_reaches_the_engine():
    class Gated(MockEngine):
        def __init__(self):
            super().__init__()
            self.gate = asyncio.Event()

        async def chat(self, req, deadline):
            await self.gate.wait()
            return await super().chat(req, deadline)

    async def go():
        clock = FakeClock(wall_start=NOV10)
        engine = Gated()
        app = create_app(
            make_settings(ENGINE_SLOTS="2", P1_MAX_SLOTS="1", BUDGET_MONTHLY_USD="10", COST_FIXED_MONTHLY_USD="1"),
            engine=engine,
            clock=clock,
        )
        async with client(app) as c:
            first = [asyncio.ensure_future(c.post("/v1/chat/completions", json=BODY, headers=P0)) for _ in range(2)]
            await asyncio.sleep(0.05)
            queued = asyncio.ensure_future(c.post("/v1/chat/completions", json=BODY, headers=P0))
            await asyncio.sleep(0.05)
            assert app.state.scheduler.stats()["queued_p0"] == 1
            app.state.budget.set_budget(0.5)  # the cap is reached while the third request waits for a slot
            engine.gate.set()
            r = await queued
            assert r.status_code == 429 and r.json()["error"]["code"] == "budget_cap_reached"
            assert [(await f).status_code for f in first] == [200, 200]  # in-flight work finishes
            assert engine.calls == 2 and app.state.scheduler.stats()["running"] == 0

    asyncio.run(go())

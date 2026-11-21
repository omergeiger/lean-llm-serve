"""Shared pieces for the replay tests: a held-open recording engine and an in-process async client.

The replays are shaped like three reference apps' traffic (summarized from their use cases, no code copied).
They run in one event loop on MockEngine with a FakeClock: no network, no weights (D1, D7).
"""

from __future__ import annotations

import asyncio

import httpx

from lean_llm_serve.app import create_app
from lean_llm_serve.engine.mock import MockEngine

URL = "/v1/chat/completions"


class RecEngine(MockEngine):
    """Records the order requests reach the engine (by the last user message) and holds each until released."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.started: list[str] = []
        self.gates: dict[str, asyncio.Event] = {}
        self.auto = False  # True: never hold

    def gate(self, tag: str) -> asyncio.Event:
        return self.gates.setdefault(tag, asyncio.Event())

    async def chat_stream(self, req, deadline):
        tag = str(req.messages[-1]["content"])
        self.started.append(tag)
        if not self.auto:
            await self.gate(tag).wait()
        async for d in super().chat_stream(req, deadline):
            yield d


def client_for(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t")


def chat(c: httpx.AsyncClient, secret: str, tag: str, **extra) -> asyncio.Task:
    """Start one request; `tag` is the user message and identifies it in `engine.started`."""
    body = {"messages": [{"role": "user", "content": tag}], **extra}
    return asyncio.ensure_future(c.post(URL, json=body, headers={"Authorization": f"Bearer {secret}"}))


async def until(cond, tries: int = 400) -> None:
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("condition not reached")


def assert_idle(app) -> None:
    """No leaked slot or queue entry."""
    assert app.state.scheduler.stats() == {"running": 0, "running_p1": 0, "queued_p0": 0, "queued_p1": 0}


def build(engine, clock, key_specs: dict[str, tuple[str, dict]], **env):
    """App in real key mode. key_specs: name -> (tier, create kwargs). Returns (app, {name: secret}, {name: key_id})."""
    from conftest import keys_app

    app, ks, _ = keys_app(clock=clock, engine=engine, **env)
    secrets, ids = {}, {}
    for name, (tier, kw) in key_specs.items():
        ids[name], secrets[name] = ks.create(name, tier, **kw)
    return app, secrets, ids


__all__ = ["RecEngine", "assert_idle", "build", "chat", "client_for", "create_app", "until", "URL"]

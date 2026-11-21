"""Shared fixtures. All tests run with LLS_TEST_MODE=1, MockEngine, no network, no weights."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from lean_llm_serve.app import create_app
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.config import Settings, load_settings
from lean_llm_serve.engine.mock import MockEngine

BASE_ENV = {
    "LLS_TEST_MODE": "1",
    "DEPLOYMENT_ID": "test-1",
    "ENGINE_HOST": "mock",
    "ALERT_SENDER": "mock",
    "AUTH_MODE": "test",
}


def make_settings(**overrides: str) -> Settings:
    return load_settings({**BASE_ENV, **overrides})


def run(coro):
    """Async test helper (AD-3: no pytest-asyncio)."""
    return asyncio.run(coro)


P0 = {"Authorization": "Bearer p0:admin"}


def p1(name: str = "guest") -> dict[str, str]:
    return {"Authorization": f"Bearer p1:{name}"}


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def engine() -> MockEngine:
    return MockEngine()


class SyncClient:
    """Sync wrapper over httpx's ASGI transport (Starlette's TestClient needs a second HTTP lib).

    Each call runs in its own event loop; responses (including SSE) are fully buffered.
    """

    def __init__(self, app) -> None:
        self.app = app

    def request(self, method: str, url: str, **kw) -> httpx.Response:
        async def go() -> httpx.Response:
            transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                return await c.request(method, url, **kw)

        return asyncio.run(go())

    def get(self, url: str, **kw) -> httpx.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw) -> httpx.Response:
        return self.request("POST", url, **kw)


@pytest.fixture
def client(settings, engine):
    return SyncClient(create_app(settings, engine=engine))


def keys_app(clock=None, engine=None, **env):
    """App in real key mode (AUTH_MODE=keys) with an in-memory store. Returns (app, KeyStore, clock)."""
    from lean_llm_serve.store import Store

    clock = clock or FakeClock()
    app = create_app(
        make_settings(AUTH_MODE="keys", **env), engine=engine or MockEngine(), clock=clock, store=Store.open(":memory:")
    )
    return app, app.state.keys, clock


def bearer(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


async def drop_before_start(app, secret: str, body: dict) -> None:
    """POST a streaming request whose client socket dies before the response starts (status client_gone)."""
    import json

    raw = json.dumps({"stream": True, "max_tokens": 50, **body}).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "root_path": "",
        "server": ("test", 80),
        "client": ("c", 1),
        "headers": [
            (b"host", b"test"),
            (b"authorization", f"Bearer {secret}".encode()),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw)).encode()),
        ],
    }
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": raw, "more_body": False}
        await asyncio.sleep(3600)

    async def send(message):
        raise OSError("client socket closed before the response started")

    try:
        await app(scope, receive, send)
    except OSError:
        pass

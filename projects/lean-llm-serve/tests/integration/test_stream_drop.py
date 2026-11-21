"""SSE response dropped before its body generator ever starts must not leak a slot or a quota reservation (FR-16, FR-21)."""

import asyncio
import json

import pytest

from conftest import keys_app

URL = "/v1/chat/completions"
MODEL = "qwen3-30b-a3b-instruct-2507"
BODY = {"model": MODEL, "messages": [{"role": "user", "content": "hello there"}], "stream": True, "max_tokens": 50}


async def _drive(app, secret: str, send_raises: bool) -> None:
    raw = json.dumps(BODY).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": URL,
        "raw_path": URL.encode(),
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
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": raw, "more_body": False}
        await asyncio.sleep(3600)  # no disconnect message: the failure is on the send side

    async def send(message):
        if send_raises:
            raise OSError("client socket closed before the response started")

    await app(scope, receive, send)


@pytest.mark.parametrize("send_raises", [True])
def test_response_dropped_before_generator_starts_releases_slot_and_settles_quota(send_raises):
    app, ks, _ = keys_app()
    key_id, secret = ks.create("guest", "P1")

    with pytest.raises(OSError):
        asyncio.run(_drive(app, secret, send_raises))

    # 'hello there' = 2 prompt tokens, nothing was streamed: charged 2, not the 52 that was reserved.
    assert app.state.scheduler.stats()["running"] == 0
    assert app.state.limits.tokens_used(key_id) == 2

"""M1.5 U4: the chat UI against a real uvicorn subprocess (mock engine, 127.0.0.1, no network, no weights).

SM-10 (Stop frees the slot or the queue place within 2 s, 20 trials each), SM-9 (a UI-shaped session leaves the
store as a non-UI client does; P1 text is never stored), SM-8 local (page, tier header, a streamed answer).
The server is stopped in a `finally`, so no process is left running.
"""

import asyncio
import contextlib
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

from conftest import make_settings
from lean_llm_serve.app import database_path
from lean_llm_serve.auth import KeyStore
from lean_llm_serve.clock import RealClock
from lean_llm_serve.store import Store
from lean_llm_serve.ui import serve

TRIALS = 20
LIMIT_S = 2.0
URL = "/v1/chat/completions"
P0_KEY = {"Authorization": "Bearer p0:admin"}
P1_KEY = {"Authorization": "Bearer p1:guest"}
# 24 words at 1 token/s: a stream that outlasts a trial. The mock reply length is 5 + len(last user text) % 20.
MODEL = "qwen3-30b-a3b-instruct-2507"
LONG = "x" * 19


@contextlib.contextmanager
def live_server(keys=(), **env):
    """Start the service. `keys` is [(name, tier)]: real keys are made in DATA_DIR first (AUTH_MODE=keys, so
    the data store is a real file); the yielded third value maps name -> Authorization header."""
    data = tempfile.mkdtemp(prefix="lls-live-")  # short path: the admin socket lives under it
    headers = {}
    if keys:
        env = {"AUTH_MODE": "keys", **env}
        settings = make_settings(DATA_DIR=data, AUTH_MODE="keys")
        store = Store.open(database_path(settings))
        ks = KeyStore(store, RealClock(), max_invited=settings.max_invited_keys)
        for name, tier in keys:
            headers[name] = {"Authorization": "Bearer " + ks.create(name, tier)[1]}
        store.conn.close()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    full = {
        "PATH": os.environ.get("PATH", ""),
        "LLS_TEST_MODE": "1", "ENGINE_HOST": "mock", "ALERT_SENDER": "mock", "AUTH_MODE": "test",
        "DEPLOYMENT_ID": "live", "TLS_MODE": "off", "LISTEN_HOST": "127.0.0.1", "LISTEN_PORT": str(port),
        "DATA_DIR": data, **env,
    }  # fmt: skip
    proc = subprocess.Popen([sys.executable, "-m", "lean_llm_serve"], env=full, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                if httpx.get(base + "/healthz", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if proc.poll() is not None:
                raise RuntimeError("server exited early: " + proc.stderr.read().decode()[-1000:])
            time.sleep(0.1)
        else:
            raise RuntimeError("server did not become healthy")
        yield base, Path(data), headers
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stderr.close()
        shutil.rmtree(data, ignore_errors=True)


def chat_body(text, **extra):
    return {"model": MODEL, "messages": [{"role": "user", "content": text}], "stream": True, **extra}


async def open_stream(base, body, headers=P0_KEY, timeout=10.0):
    """POST a streamed chat and return (client, response, line iterator) once the headers have arrived."""
    client = httpx.AsyncClient(base_url=base, timeout=timeout)
    request = client.build_request("POST", URL, json=body, headers=headers)
    response = await client.send(request, stream=True)
    return client, response, response.aiter_lines()


async def first_data(lines):
    async for line in lines:
        if line.startswith("data:"):
            return line
    return None


async def close(client, response=None):
    """Stop: drop the connection, as the page's abort does."""
    if response is not None:
        await response.aclose()
    await client.aclose()


# ---- SM-10 -----------------------------------------------------------------------------------------

SLOW = {"ENGINE_SLOTS": "2", "P1_MAX_SLOTS": "1", "P0_MAX_DEPTH": "1", "MOCK_TOKENS_PER_S": "1"}


@pytest.fixture(scope="module")
def slow_server():
    with live_server(**SLOW) as (base, _, _h):
        yield base


def test_sm10_stop_while_running_frees_the_slot(slow_server):
    """Both slots busy and one request waiting; Stop one running stream: the waiting one streams within 2 s."""

    async def trial():
        a = await open_stream(slow_server, chat_body(LONG))
        b = await open_stream(slow_server, chat_body(LONG))
        assert await first_data(a[2]) and await first_data(b[2])  # both slots are running
        waiting = asyncio.create_task(open_stream(slow_server, chat_body(LONG)))
        await asyncio.sleep(0.1)
        assert not waiting.done()  # queued behind the two running streams
        t0 = time.monotonic()
        await close(a[0], a[1])
        c = await asyncio.wait_for(waiting, LIMIT_S)
        got = await asyncio.wait_for(first_data(c[2]), LIMIT_S)
        elapsed = time.monotonic() - t0
        await asyncio.gather(close(b[0], b[1]), close(c[0], c[1]))
        assert got is not None
        return elapsed

    times = [asyncio.run(trial()) for _ in range(TRIALS)]
    assert max(times) < LIMIT_S


def test_sm10_stop_while_queued_frees_the_queue_place(slow_server):
    """Queue depth 1, both slots busy, one request queued. Stop the queued one: a new request is admitted
    (not queue_full) within 2 s."""

    async def admitted(base):
        deadline = time.monotonic() + LIMIT_S
        while True:
            client = httpx.AsyncClient(base_url=base, timeout=0.15)
            try:
                response = await client.send(client.build_request("POST", URL, json=chat_body(LONG), headers=P0_KEY), stream=True)
                refused = response.status_code
                await response.aclose()
            except httpx.ReadTimeout:
                return True  # no answer yet: it is waiting in the queue, which is admission
            finally:
                await client.aclose()
            assert refused == 429
            if time.monotonic() > deadline:
                return False
            await asyncio.sleep(0.05)

    async def trial(first):
        a = await open_stream(slow_server, chat_body(LONG))
        b = await open_stream(slow_server, chat_body(LONG))
        assert await first_data(a[2]) and await first_data(b[2])
        queued = asyncio.create_task(open_stream(slow_server, chat_body(LONG)))
        await asyncio.sleep(0.1)
        assert not queued.done()
        if first:  # the queue really is full now: a second waiting request is refused at once
            probe = httpx.AsyncClient(base_url=slow_server, timeout=2)
            r = await probe.post(URL, json=chat_body(LONG), headers=P0_KEY)
            await probe.aclose()
            assert r.status_code == 429 and r.json()["error"]["code"] == "queue_full"
        queued.cancel()  # Stop while queued
        with contextlib.suppress(asyncio.CancelledError):
            await queued
        t0 = time.monotonic()
        ok = await admitted(slow_server)
        elapsed = time.monotonic() - t0
        await asyncio.gather(close(a[0], a[1]), close(b[0], b[1]))
        return ok, elapsed

    results = [asyncio.run(trial(i == 0)) for i in range(TRIALS)]
    assert all(ok for ok, _ in results)
    assert max(t for _, t in results) < LIMIT_S


# ---- SM-9 ------------------------------------------------------------------------------------------

P1_CANARY = "p1live-canary-5d2e8a41c7"
P0_CANARY = "p0live-canary-3b9f60d2e8"


def rows(db, name):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return con.execute(
            "SELECT tier, status, error_code, stream FROM requests WHERE key_id IN "
            "(SELECT id FROM keys WHERE name = ?) ORDER BY id",
            (name,),
        ).fetchall(), con.execute("SELECT COUNT(*) FROM content").fetchone()[0]
    finally:
        con.close()


async def ui_session(base, headers, canary):
    """What the page sends: /v1/models, then streamed turns with history and no max_tokens; one Stop."""
    async with httpx.AsyncClient(base_url=base, timeout=10) as c:
        models = await c.get("/v1/models", headers=headers)
        model = models.json()["data"][0]["id"]
    history = [{"role": "user", "content": canary}]
    for turn in range(2):
        client, response, lines = await open_stream(base, {"model": model, "messages": history, "stream": True}, headers)
        text = ""
        async for line in lines:
            if line.startswith("data:") and "[DONE]" not in line:
                text += json.loads(line[5:])["choices"][0]["delta"].get("content", "")
        await close(client, response)
        history += [{"role": "assistant", "content": text}, {"role": "user", "content": f"{canary} again {turn}"}]
    client, response, lines = await open_stream(base, {"model": model, "messages": history, "stream": True}, headers)
    await first_data(lines)
    await close(client, response)  # Stop


async def api_session(base, headers, canary):
    """The same three requests from a non-UI client: other sampling fields, no UI-specific shape."""
    async with httpx.AsyncClient(base_url=base, timeout=10) as c:
        await c.get("/v1/models", headers=headers)
    history = [{"role": "user", "content": canary}]
    for _ in range(2):
        client, response, lines = await open_stream(
            base, {"messages": history, "stream": True, "max_tokens": 64, "temperature": 0.2}, headers
        )
        async for _line in lines:
            pass
        await close(client, response)
        history += [{"role": "assistant", "content": "ok"}, {"role": "user", "content": canary + " more"}]
    client, response, lines = await open_stream(base, {"messages": history, "stream": True, "max_tokens": 64}, headers)
    await first_data(lines)
    await close(client, response)


def wait_for(predicate, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def test_sm9_ui_session_leaves_the_same_rows_and_no_p1_text():
    with live_server(keys=[("guest", "P1"), ("other", "P1")], MOCK_TOKENS_PER_S="20") as (base, data, h):
        db = database_path(make_settings(DATA_DIR=str(data)))
        asyncio.run(ui_session(base, h["guest"], P1_CANARY))
        asyncio.run(api_session(base, h["other"], P1_CANARY))
        wait_for(lambda: len(rows(db, "other")[0]) == 3 and len(rows(db, "guest")[0]) == 3)
        ui_rows, content = rows(db, "guest")
        api_rows, _ = rows(db, "other")
        assert len(ui_rows) == 3 and ui_rows == api_rows  # FR-24: the UI adds nothing the API does not
        assert all(r[0] == "P1" and r[3] == 1 for r in ui_rows)
        assert content == 0  # P1 content is never stored
        leaks = [str(p) for p in data.rglob("*") if p.is_file() and P1_CANARY.encode() in p.read_bytes()]
        assert leaks == []


def test_sm9_p0_completed_turn_is_stored_with_its_message_list_and_a_stopped_one_is_not():
    with live_server(keys=[("boss", "P0")], MOCK_TOKENS_PER_S="20") as (base, data, h):
        db = database_path(make_settings(DATA_DIR=str(data)))
        history = [
            {"role": "user", "content": "first question"},
            {"role": "assistant", "content": "first answer"},
            {"role": "user", "content": P0_CANARY},
        ]

        async def go():
            client, response, lines = await open_stream(base, {"model": MODEL, "messages": history, "stream": True}, h["boss"])
            async for _line in lines:
                pass
            await close(client, response)
            client, response, lines = await open_stream(base, chat_body(LONG + " stopped"), h["boss"])
            await first_data(lines)
            await close(client, response)  # Stop: not a completed turn

        asyncio.run(go())

        def stored():
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                return con.execute("SELECT messages, completion FROM content").fetchall()
            finally:
                con.close()

        assert wait_for(lambda: len(stored()) >= 1)
        time.sleep(0.5)
        found = stored()
        assert len(found) == 1  # the stopped turn left no content
        messages, completion = found[0]
        assert json.loads(messages) == history and completion != ""


# ---- SM-8 (local) ----------------------------------------------------------------------------------


def test_sm8_local_page_tier_header_and_a_streamed_answer():
    with live_server() as (base, _, _h):
        page = httpx.get(base + "/chat", timeout=5)
        assert page.status_code == 200 and page.headers["content-type"] == "text/html; charset=utf-8"
        assert page.headers["content-security-policy"] == serve.CSP
        assert 'data-p0-days="30"' in page.text
        for name in serve.FILES:
            assert httpx.get(f"{base}/chat/{name}", timeout=5).status_code == 200
        for headers, tier in ((P0_KEY, "P0"), (P1_KEY, "P1")):
            r = httpx.get(base + "/v1/models", headers=headers, timeout=5)
            assert r.status_code == 200 and r.headers["x-lls-tier"] == tier
        assert "x-lls-tier" not in httpx.get(base + "/healthz", timeout=5).headers

        async def stream():
            client, response, lines = await open_stream(base, chat_body("hello there"), P1_KEY)
            body = [line async for line in lines]
            await close(client, response)
            return response.status_code, body

        status, body = asyncio.run(stream())
        assert status == 200 and body[-2:] != [] and any("[DONE]" in line for line in body)
        assert any('"content"' in line for line in body)

"""Step 7: content write path (FR-24, SM-7). P0 successful requests only; P1 and failures store nothing."""

import asyncio
import json

import pytest

from conftest import SyncClient, bearer, drop_before_start, keys_app
from lean_llm_serve.engine.mock import MockEngine

URL = "/v1/chat/completions"
MSGS = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hello there"}]
BODY = {"messages": MSGS}
RF = {"type": "json_schema", "json_schema": {"name": "v", "schema": {"type": "object"}}}


def make(engine=None):
    app, ks, _ = keys_app(engine=engine)
    _, p0 = ks.create("boss", "P0")
    _, p1 = ks.create("guest", "P1")
    return app, SyncClient(app), bearer(p0), bearer(p1)


def rows(app):
    return app.state.store.conn.execute("SELECT * FROM content").fetchall()


def sse_text(r) -> str:
    out = ""
    for block in r.text.split("\n\n"):
        if block.startswith("data: {"):
            for ch in json.loads(block[6:])["choices"]:
                out += ch["delta"].get("content", "")
    return out


def test_p0_json_stores_exact_text_ids_and_messages():
    app, c, p0, _ = make()
    r = c.post(URL, json=BODY, headers=p0)
    (row,) = rows(app)
    req = app.state.store.conn.execute("SELECT * FROM requests").fetchone()
    assert row["request_id"] == req["id"] and row["ts"] == req["ts"] and row["key_id"] == req["key_id"]
    assert row["response_id"] == r.json()["id"]
    assert row["completion"] == r.json()["choices"][0]["message"]["content"]
    assert json.loads(row["messages"]) == MSGS


def test_p0_sse_stores_the_joined_deltas():
    app, c, p0, _ = make()
    r = c.post(URL, json={**BODY, "stream": True}, headers=p0)
    (row,) = rows(app)
    assert row["completion"] == sse_text(r) and row["completion"]
    assert row["response_id"] in r.text


@pytest.mark.parametrize("stream", [False, True])
def test_p1_stores_nothing(stream):
    app, c, _, p1 = make()
    assert c.post(URL, json={**BODY, "stream": stream}, headers=p1).status_code == 200
    assert rows(app) == []
    assert app.state.store.conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 1


def test_p1_sse_never_buffers_text(monkeypatch):
    app, c, _, p1 = make()
    seen = []
    orig = app.state.ledger.record_content
    monkeypatch.setattr(app.state.ledger, "record_content", lambda *a: (seen.append(a), orig(*a)))
    c.post(URL, json={**BODY, "stream": True}, headers=p1)
    assert seen == []  # the SSE path does not even call it for P1, so no text was joined


def test_ledger_refuses_p1_content_itself():
    app, _, _, _ = make()
    led = app.state.ledger
    rid = led.record_request("k", "P1", "ok")
    led.record_content(rid, "k", "P1", "chatcmpl-x", "[]", "secret")
    assert rows(app) == []


def test_errors_store_no_content():
    app, c, p0, _ = make(MockEngine(reply="not json"))
    assert c.post(URL, json={**BODY, "response_format": RF}, headers=p0).status_code == 502
    assert c.post(URL, json={"messages": []}, headers=p0).status_code == 400
    assert rows(app) == []
    assert app.state.store.conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 2


def test_failing_engine_stream_stores_no_content():
    app, c, p0, _ = make(MockEngine(fail="error", fail_after_tokens=2))
    c.post(URL, json={**BODY, "stream": True}, headers=p0)
    assert rows(app) == []


def test_client_gone_stores_no_content():
    app, ks, _ = keys_app()
    _, secret = ks.create("boss", "P0")
    asyncio.run(drop_before_start(app, secret, BODY))
    assert app.state.store.conn.execute("SELECT status FROM requests").fetchone()[0] == "client_gone"
    assert rows(app) == []


def test_capped_row_stores_no_content():
    from lean_llm_serve import wakes

    app, c, p0, _ = make()
    wakes.REQUESTS_MAX_PER_KEY_DAY, old = 0, wakes.REQUESTS_MAX_PER_KEY_DAY
    try:
        assert c.post(URL, json=BODY, headers=p0).status_code == 200
    finally:
        wakes.REQUESTS_MAX_PER_KEY_DAY = old
    assert rows(app) == []


def test_failing_content_write_still_returns_200(caplog):
    app, c, p0, _ = make()
    app.state.store.conn.execute("DROP TABLE content")
    assert c.post(URL, json=BODY, headers=p0).status_code == 200
    assert c.post(URL, json={**BODY, "stream": True}, headers=p0).status_code == 200
    assert "content_record_failed" in caplog.text and "hello there" not in caplog.text
    assert app.state.store.conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 2

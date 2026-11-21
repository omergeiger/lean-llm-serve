"""SM-7 canary: a unique P1 string must appear in no file under DATA_DIR and no log or error body (FR-25)."""

import asyncio
import logging
import sqlite3

from conftest import SyncClient, bearer, drop_before_start
from lean_llm_serve.app import database_path
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.store import Store
from lean_llm_serve.store.retention import sweep

URL = "/v1/chat/completions"
P1_CANARY = "p1canary-7f3a9c1e5b2d4086"
P0_CANARY = "p0canary-91c4e7a05d3b6f28"
RF = {"type": "json_schema", "json_schema": {"name": "v", "schema": {"type": "object"}}}


def body(canary: str, **extra) -> dict:
    return {"messages": [{"role": "user", "content": canary}], "user": canary, **extra}


def files_containing(root, needle: str) -> list[str]:
    return [str(p) for p in root.rglob("*") if p.is_file() and needle.encode() in p.read_bytes()]


def make(tmp_path, engine=None):
    from conftest import make_settings
    from lean_llm_serve.app import create_app
    from lean_llm_serve.clock import FakeClock

    clock = FakeClock()
    settings = make_settings(AUTH_MODE="keys", DATA_DIR=str(tmp_path))
    app = create_app(settings, engine=engine or MockEngine(), clock=clock, store=Store.open(database_path(settings)))
    return app, clock


def test_p1_canary_is_never_stored_or_logged(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    app, _ = make(tmp_path)
    _, p1 = app.state.keys.create("guest", "P1")
    c = SyncClient(app)
    bodies = [
        c.post(URL, json=body(P1_CANARY), headers=bearer(p1)).text,
        c.post(URL, json=body(P1_CANARY, stream=True), headers=bearer(p1)).text,
    ]
    # structured-output failure on the same app: the failing engine output is the canary too
    app.state.engine = MockEngine(reply=P1_CANARY)
    r = c.post(URL, json=body(P1_CANARY, response_format=RF), headers=bearer(p1))
    assert r.status_code == 502
    assert P1_CANARY not in r.text
    # client disconnect: response dropped before the stream starts
    app.state.engine = MockEngine()
    asyncio.run(drop_before_start(app, p1, body(P1_CANARY)))
    assert app.state.store.conn.execute("SELECT status FROM requests ORDER BY id DESC").fetchone()[0] == "client_gone"
    app.state.store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert files_containing(tmp_path, P1_CANARY) == []  # lls.db, -wal and -shm
    assert P1_CANARY not in caplog.text
    # error bodies and error log lines of rejected requests
    bad = c.post(URL, json={"messages": [{"role": "user", "content": P1_CANARY}], "tools": [1]}, headers=bearer(p1))
    assert bad.status_code == 400 and P1_CANARY not in bad.text and P1_CANARY not in caplog.text
    assert all(P1_CANARY not in t for t in bodies)
    assert app.state.store.conn.execute("SELECT COUNT(*) FROM content").fetchone()[0] == 0


def test_p0_canary_is_stored_then_leaves_db_and_wal_after_retention(tmp_path):
    app, clock = make(tmp_path)
    _, p0 = app.state.keys.create("boss", "P0")
    r = SyncClient(app).post(URL, json=body(P0_CANARY), headers=bearer(p0))
    assert r.status_code == 200
    conn = app.state.store.conn
    assert P0_CANARY in conn.execute("SELECT messages FROM content").fetchone()[0]
    assert files_containing(tmp_path, P0_CANARY)  # present (db or wal) while retained

    asyncio.run(clock.advance(31 * 86400))
    counts = sweep(conn, app.state.settings.retention, clock.wall())
    assert counts["content"] == 1 and counts["requests"] == 1
    assert files_containing(tmp_path, P0_CANARY) == []
    assert conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 0
    # a second connection sees the same: nothing left
    other = sqlite3.connect(database_path(app.state.settings))
    assert other.execute("SELECT COUNT(*) FROM content").fetchone()[0] == 0
    other.close()

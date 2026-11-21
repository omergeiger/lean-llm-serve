"""Step 7: the retention sweeper (FR-24, FR-25, AD-34). Fake clock, in-memory store."""

import asyncio
import datetime
import logging

from conftest import make_settings, run
from lean_llm_serve.app import create_app
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.config import DEFAULT_RETENTION
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.store import Store
from lean_llm_serve.store import retention as ret
from lean_llm_serve.store.retention import sweep

DAY = 86400
NOW = 1_800_000_000


def day_str(ts: int) -> str:
    return datetime.datetime.fromtimestamp(ts, datetime.UTC).strftime("%Y-%m-%d")


def count(store: Store, table: str) -> int:
    return store.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def req(store: Store, ts: int, tier: str = "P0") -> int:
    return store.conn.execute(
        "INSERT INTO requests (ts, key_id, tier, status) VALUES (?, 'k', ?, 'ok')", (ts, tier)).lastrowid


def test_requests_pruned_per_tier_at_metadata_days():
    s = Store.open(":memory:")
    for tier in ("P0", "P1"):
        req(s, NOW - 30 * DAY - 1, tier)
        req(s, NOW - 30 * DAY + 1, tier)
    assert sweep(s.conn, DEFAULT_RETENTION, NOW)["requests"] == 2
    assert [r[0] for r in s.conn.execute("SELECT ts FROM requests ORDER BY ts")] == [NOW - 30 * DAY + 1] * 2


def test_requests_cutoff_honors_different_tier_metadata_days():
    s = Store.open(":memory:")
    req(s, NOW - 10 * DAY, "P0")
    req(s, NOW - 10 * DAY, "P1")
    assert sweep(s.conn, {"P0": (30, 30), "P1": (0, 7)}, NOW)["requests"] == 1
    assert s.conn.execute("SELECT tier FROM requests").fetchone()[0] == "P0"


def test_content_pruned_at_p0_content_days():
    s = Store.open(":memory:")
    for i, ts in enumerate((NOW - 30 * DAY - 1, NOW - 30 * DAY + 1)):
        s.conn.execute("INSERT INTO content VALUES (?, ?, 'k', ?, '[]', 'x')", (i + 1, ts, f"chatcmpl-{i}"))
    assert sweep(s.conn, DEFAULT_RETENTION, NOW)["content"] == 1
    assert s.conn.execute("SELECT request_id FROM content").fetchone()[0] == 2


def test_content_days_zero_empties_content():
    s = Store.open(":memory:")
    s.conn.execute("INSERT INTO content VALUES (1, ?, 'k', 'chatcmpl-a', '[]', 'x')", (NOW,))
    assert sweep(s.conn, {"P0": (0, 30), "P1": (0, 30)}, NOW)["content"] == 1
    assert count(s, "content") == 0


def test_usage_and_awake_daily_pruned_at_400_days_by_utc_date():
    s = Store.open(":memory:")
    old, new = day_str(NOW - 401 * DAY), day_str(NOW - 399 * DAY)
    for d in (old, new):
        s.conn.execute("INSERT INTO usage_daily (key_id, day) VALUES ('k', ?)", (d,))
        s.conn.execute("INSERT INTO awake_daily (day) VALUES (?)", (d,))
    out = sweep(s.conn, DEFAULT_RETENTION, NOW)
    assert out["usage_daily"] == 1 and out["awake_daily"] == 1
    assert s.conn.execute("SELECT day FROM usage_daily").fetchone()[0] == new
    assert s.conn.execute("SELECT day FROM awake_daily").fetchone()[0] == new


def test_wakes_pruned_at_400_days_but_never_an_open_wake():
    s = Store.open(":memory:")
    ins = "INSERT INTO wakes (started_at, cause, tier, ended_at) VALUES (?, 'cli', 'P0', ?)"
    s.conn.execute(ins, (NOW - 401 * DAY, NOW - 401 * DAY + 5))  # old, ended: goes
    s.conn.execute(ins, (NOW - 399 * DAY, NOW - 399 * DAY + 5))  # recent: stays
    s.conn.execute(ins, (NOW - 500 * DAY, None))  # old but still open: stays
    assert sweep(s.conn, DEFAULT_RETENTION, NOW)["wakes"] == 1
    assert count(s, "wakes") == 2


def test_audit_pruned_at_400_days():
    s = Store.open(":memory:")
    for ts in (NOW - 400 * DAY - 1, NOW - 400 * DAY + 1):
        s.conn.execute("INSERT INTO audit (ts, actor, action, detail) VALUES (?, 'cli', 'a', '{}')", (ts,))
    assert sweep(s.conn, DEFAULT_RETENTION, NOW)["audit"] == 1
    assert count(s, "audit") == 1


def test_sweep_tolerates_tables_from_later_steps_and_leaves_them_alone():
    s = Store.open(":memory:")  # no meter/alerts tables yet
    assert set(sweep(s.conn, DEFAULT_RETENTION, NOW)) == {"requests", "content", "usage_daily", "awake_daily", "wakes", "audit"}


def test_sweep_checkpoints_wal_only_after_deleting_content(tmp_path, monkeypatch):
    s = Store.open(tmp_path / "lls.db")
    calls = []
    monkeypatch.setattr(ret, "checkpoint", lambda conn: calls.append(1))
    sweep(s.conn, DEFAULT_RETENTION, NOW)
    assert calls == []
    s.conn.execute("INSERT INTO content VALUES (1, 1, 'k', 'chatcmpl-a', '[]', 'x')")
    sweep(s.conn, DEFAULT_RETENTION, NOW)
    assert calls == [1]


# ---- the loop ----------------------------------------------------------------------------


def test_sweeper_runs_at_startup_then_hourly_and_stops_on_shutdown():
    async def go():
        clock = FakeClock()
        store = Store.open(":memory:")
        app = create_app(make_settings(), engine=MockEngine(), clock=clock, store=store)
        wall = int(clock.wall())
        store.conn.execute("INSERT INTO requests (ts, key_id, tier, status) VALUES (?, 'k', 'P1', 'ok')", (wall - 31 * DAY,))
        async with app.router.lifespan_context(app):
            await clock.advance(0)
            assert count(store, "requests") == 0  # startup sweep
            store.conn.execute("INSERT INTO requests (ts, key_id, tier, status) VALUES (?, 'k', 'P1', 'ok')", (wall - 31 * DAY,))
            await clock.advance(3599)
            assert count(store, "requests") == 1
            await clock.advance(1)
            assert count(store, "requests") == 0  # hourly run
        store.conn.execute("INSERT INTO requests (ts, key_id, tier, status) VALUES (?, 'k', 'P1', 'ok')", (wall - 31 * DAY,))
        await clock.advance(7200)
        assert count(store, "requests") == 1  # no sweeping after shutdown

    run(go())


def test_sweeper_survives_a_failing_run(monkeypatch, caplog):
    async def go():
        clock = FakeClock()
        store = Store.open(":memory:")
        n = {"calls": 0}
        real = ret.sweep

        def flaky(conn, retention, now):
            n["calls"] += 1
            if n["calls"] == 1:
                raise RuntimeError("boom with secret-detail")
            return real(conn, retention, now)

        monkeypatch.setattr(ret, "sweep", flaky)
        task = asyncio.ensure_future(ret.sweep_loop(store.conn, DEFAULT_RETENTION, clock))
        await clock.advance(0)
        assert n["calls"] == 1
        await clock.advance(3600)
        assert n["calls"] == 2
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    with caplog.at_level(logging.INFO, logger="lean_llm_serve"):
        run(go())
    assert "retention_sweep_failed" in caplog.text and "secret-detail" not in caplog.text
    assert "retention_sweep requests=0" in caplog.text

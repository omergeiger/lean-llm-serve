"""Step 5: request metadata (FR-23), /admin/usage, GPU-seconds and the `lls usage` CLI."""

import io
import json

from conftest import BASE_ENV, SyncClient, bearer, keys_app
from lean_llm_serve import cli
from lean_llm_serve.store import Store

BODY = {"messages": [{"role": "user", "content": "hi"}]}

SECRET_TEXT = "zebra-canary-text"


def make(**env):
    app, ks, clock = keys_app(**env)
    _, admin = ks.create("boss", "P0")
    _, guest = ks.create("guest", "P1")
    return app, SyncClient(app), bearer(admin), bearer(guest), clock


def test_requests_table_records_metadata_for_all_tiers_and_never_content():
    app, c, admin, guest, _ = make()
    body = {"messages": [{"role": "user", "content": SECRET_TEXT}], "user": SECRET_TEXT}
    assert c.post("/v1/chat/completions", json=body, headers=admin).status_code == 200
    assert c.post("/v1/chat/completions", json={**body, "stream": True}, headers=guest).status_code == 200
    assert c.post("/v1/chat/completions", json={"messages": []}, headers=guest).status_code == 400
    rows = app.state.store.conn.execute("SELECT * FROM requests ORDER BY id").fetchall()
    assert [(r["tier"], r["status"], r["stream"], r["error_code"]) for r in rows] == [
        ("P0", "ok", 0, None),
        ("P1", "ok", 1, None),
        ("P1", "error", 0, "invalid_request"),
    ]
    assert rows[0]["prompt_tokens"] > 0 and rows[0]["completion_tokens"] > 0
    dump = json.dumps([list(r) for r in rows]) + json.dumps(
        [list(r) for r in app.state.store.conn.execute("SELECT * FROM usage_daily")]
    )
    assert SECRET_TEXT not in dump
    cols = {r[1] for r in app.state.store.conn.execute("PRAGMA table_info(requests)")}
    assert not cols & {"content", "prompt", "session_id", "user"}


def test_admin_usage_is_admin_only_and_reports_per_key_figures():
    app, c, admin, guest, _ = make()
    c.post("/v1/chat/completions", json=BODY, headers=guest)
    assert c.get("/admin/usage", headers=guest).status_code == 403
    assert c.get("/admin/usage").status_code == 401
    r = c.get("/admin/usage", headers=admin)
    assert r.status_code == 200
    data = r.json()
    row = next(k for k in data["keys"] if k["name"] == "guest")
    assert row["tier"] == "P1" and row["requests"] == 1 and row["tokens"] > 0 and row["wakes"] == 0
    assert data["awake"]["p1_allowance_s"] == 7200
    assert c.get("/admin/usage?day=nope", headers=admin).status_code == 400
    assert c.get("/admin/usage?day=2001-01-01", headers=admin).json()["keys"] == []


def test_wakes_and_gpu_seconds_show_in_the_report():
    app, c, admin, guest, clock = make()
    led = app.state.ledger
    kid = app.state.keys.resolve(guest["Authorization"]).key_id
    led.start("request", kid, "P1")
    led.add_gpu_s(kid, 42.5)
    row = next(k for k in c.get("/admin/usage", headers=admin).json()["keys"] if k["name"] == "guest")
    assert row["wakes"] == 1 and row["gpu_s"] == 42.5


def test_lls_usage_cli(tmp_path):
    env = {**BASE_ENV, "AUTH_MODE": "keys", "DATA_DIR": str(tmp_path)}

    def lls(*argv):
        out, err = io.StringIO(), io.StringIO()
        return cli.main(list(argv), env=env, out=out, err=err), out.getvalue(), err.getvalue()

    lls("keys", "create", "alice", "--tier", "P1")
    from lean_llm_serve.clock import RealClock
    from lean_llm_serve.wakes import WakeLedger

    store = Store.open(tmp_path / "lls.db")
    kid = store.conn.execute("SELECT id FROM keys").fetchone()[0]
    led = WakeLedger(store, RealClock())
    led.add_gpu_s(kid, 12.0)
    led.start("request", kid, "P1")
    store.close()
    code, out, _ = lls("usage")
    assert code == 0 and "alice" in out and "12.0" in out and "allowance" in out
    code, out, _ = lls("usage", "--json")
    assert json.loads(out)["keys"][0]["wakes"] == 1
    assert lls("usage", "--day", "bad")[0] == 1


def test_day_parameter_is_strict_and_recording_is_bounded():
    from lean_llm_serve import wakes

    app, c, admin, guest, clock = make()
    for bad in ("2026-1-5", "20260105", "2026-13-01", "%D9%A2026", "2026-01-05%20", "", "x" * 5000):
        assert c.get(f"/admin/usage?day={bad}", headers=admin).status_code == 400, bad
    assert c.get("/admin/usage?day=0001-01-01", headers=admin).status_code == 200
    led = app.state.ledger
    wakes.REQUESTS_MAX_PER_KEY_DAY, old = 3, wakes.REQUESTS_MAX_PER_KEY_DAY
    try:
        for _ in range(10):
            led.record_request("k1", "P1", "error", error_code="rate_limit_exceeded")
    finally:
        wakes.REQUESTS_MAX_PER_KEY_DAY = old
    assert app.state.store.conn.execute("SELECT COUNT(*) FROM requests WHERE key_id='k1'").fetchone()[0] == 3
    # Deletion belongs to the sweeper (AD-34): recording never prunes.
    app.state.store.conn.execute("UPDATE requests SET ts = 1")
    assert led.record_request("k2", "P1", "ok") is not None
    assert app.state.store.conn.execute("SELECT COUNT(*) FROM requests").fetchone()[0] == 4


def test_recording_failure_never_breaks_a_request():
    app, c, admin, guest, _ = make()
    app.state.store.conn.execute("DROP TABLE requests")
    assert c.post("/v1/chat/completions", json=BODY, headers=guest).status_code == 200

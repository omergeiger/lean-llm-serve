"""NFR-10: after a crash or a stop, in-flight requests fail with a retriable error and usage data survives.

Runs `python -m lean_llm_serve` as a real subprocess (test mode, mock engine, file-backed DATA_DIR, loopback port).
- SIGKILL: clients see a transport error (a connection error any OpenAI-style client retries), never a success.
  After a restart on the same DATA_DIR: /readyz answers, rows of finished requests are intact, open `wakes`
  rows are closed as `lost` (AD-39), and a new request is served.
- SIGTERM: queued requests get an explicit 503 with Retry-After at once (AD-56); running ones finish.
The 2-minute automatic restart itself is a RUNBOOK check (compose `restart: unless-stopped`).
"""

import asyncio
import contextlib
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from lean_llm_serve.auth import KeyStore
from lean_llm_serve.clock import RealClock
from lean_llm_serve.store import Store

SHORT = {"messages": [{"role": "user", "content": "a"}], "max_tokens": 64}  # 6 mock words
LONG = {"messages": [{"role": "user", "content": "x" * 19}], "max_tokens": 64}  # 24 mock words
TOKENS_PER_S = 6  # LONG takes about 4 s, SHORT about 1 s


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Service:
    """The service as a child process. Always stopped by `stop()` (use in a finally block)."""

    def __init__(self, data_dir: Path, port: int) -> None:
        self.port, self.proc = port, None
        self.env = {
            **os.environ,
            "LLS_TEST_MODE": "1",
            "DEPLOYMENT_ID": "crash-test",
            "ENGINE_HOST": "mock",
            "ALERT_SENDER": "mock",
            "AUTH_MODE": "keys",
            "TLS_MODE": "off",
            "DATA_DIR": str(data_dir),
            "LISTEN_HOST": "127.0.0.1",
            "LISTEN_PORT": str(port),
            "ENGINE_SLOTS": "2",
            "P1_MAX_SLOTS": "1",
            "MOCK_TOKENS_PER_S": str(TOKENS_PER_S),
            "LOG_LEVEL": "warning",
        }

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "lean_llm_serve"], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            assert self.proc.poll() is None, "service exited during startup"
            with contextlib.suppress(httpx.HTTPError):
                if httpx.get(self.url + "/readyz", timeout=1).status_code == 200:
                    return
            time.sleep(0.1)
        raise AssertionError("service did not become ready")

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.kill()
        if self.proc is not None:
            self.proc.wait(timeout=10)


def make_key(data_dir: Path) -> str:
    store = Store.open(str(data_dir / "lls.db"))
    _, secret = KeyStore(store, RealClock(), max_invited=10).create("boss", "P0")
    store.conn.close()
    return secret


def query(data_dir: Path, sql: str) -> list[tuple]:
    conn = sqlite3.connect(str(data_dir / "lls.db"), timeout=5)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


async def run_burst(svc: Service, secret: str, trigger) -> list:
    """2 running + 3 queued LONG requests; `trigger()` runs once they are in flight; returns their outcomes."""
    async with httpx.AsyncClient(base_url=svc.url, timeout=30) as c:
        hdr = {"Authorization": f"Bearer {secret}"}
        tasks = [asyncio.ensure_future(c.post("/v1/chat/completions", json=LONG, headers=hdr)) for _ in range(5)]
        await asyncio.sleep(1.0)  # 2 hold slots, 3 wait in the queue
        assert not any(t.done() for t in tasks)
        trigger()
        return await asyncio.gather(*tasks, return_exceptions=True)


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "data"
    d.mkdir()
    return d


def test_sigkill_clients_get_transport_error_and_restart_recovers(data_dir):
    secret = make_key(data_dir)
    svc = Service(data_dir, free_port())
    try:
        svc.start()
        r = httpx.post(svc.url + "/v1/chat/completions", json=SHORT, headers={"Authorization": f"Bearer {secret}"}, timeout=20)
        assert r.status_code == 200  # one request finished before the crash
        conn = sqlite3.connect(str(data_dir / "lls.db"), timeout=5)
        conn.execute("INSERT INTO wakes (started_at, cause, tier) VALUES (?, 'request', 'P0')", (int(time.time()),))
        conn.commit()
        conn.close()

        outcomes = asyncio.run(run_burst(svc, secret, lambda: svc.proc.send_signal(signal.SIGKILL)))
        assert len(outcomes) == 5
        assert all(isinstance(o, httpx.TransportError) for o in outcomes), outcomes  # retriable: never a success
        svc.proc.wait(timeout=10)

        # What was written before the kill is there: the finished request has its row, the killed ones none.
        assert query(data_dir, "SELECT status FROM requests") == [("ok",)]
        assert query(data_dir, "SELECT end_reason FROM wakes") == [(None,)]

        svc.start()  # restart on the same DATA_DIR
        assert query(data_dir, "SELECT end_reason FROM wakes") == [("lost",)]  # AD-39
        assert query(data_dir, "SELECT status FROM requests") == [("ok",)]
        r = httpx.post(svc.url + "/v1/chat/completions", json=SHORT, headers={"Authorization": f"Bearer {secret}"}, timeout=20)
        assert r.status_code == 200
        assert [s for (s,) in query(data_dir, "SELECT status FROM requests")] == ["ok", "ok"]
        # AD-62: reservations of the 5 killed requests stay counted (fail closed, bounded by in-flight x max_tokens).
        (used,) = query(data_dir, "SELECT tokens FROM usage_daily")[0]
        assert used <= 2 * 12 + 5 * (6 + 64) + 6, used
    finally:
        svc.stop()


def test_sigterm_fails_queued_requests_with_retry_after_and_drains_running(data_dir):
    secret = make_key(data_dir)
    svc = Service(data_dir, free_port())
    try:
        svc.start()
        t0 = time.monotonic()
        outcomes = asyncio.run(run_burst(svc, secret, lambda: svc.proc.send_signal(signal.SIGTERM)))
        assert all(isinstance(o, httpx.Response) for o in outcomes), outcomes
        ok = [o for o in outcomes if o.status_code == 200]
        refused = [o for o in outcomes if o.status_code != 200]
        assert len(ok) == 2 and len(refused) == 3  # running requests drained, queued ones refused
        for o in refused:
            assert o.status_code == 503 and o.headers["retry-after"].isdigit()
            err = o.json()["error"]
            assert err["code"] == "queue_wait_timeout" and err["retry_after_s"] >= 5
        assert svc.proc.wait(timeout=10) in (0, -signal.SIGTERM)  # uvicorn re-raises the captured signal after a clean stop
        assert time.monotonic() - t0 < 12  # not held up by the queue (3 more requests would add about 8 s)
        assert sorted(s for (s,) in query(data_dir, "SELECT status FROM requests")) == ["error"] * 3 + ["ok"] * 2
    finally:
        svc.stop()

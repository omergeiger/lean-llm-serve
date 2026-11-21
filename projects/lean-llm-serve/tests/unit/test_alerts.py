"""Budget email alerts (FR-34, T35, T36, S22, S25, S26): MockSender for the logic, a loopback stub for the SMTP path."""

import asyncio
import base64
import calendar
import io
import json
import logging
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time

import pytest

from conftest import BASE_ENV, make_settings, run
from lean_llm_serve import admin_socket, cli
from lean_llm_serve.alerts import AlertConfig, Alerts, MockSender, SmtpSender, build_alerts, build_message, mask_address
from lean_llm_serve.app import create_app
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.config import ConfigError
from lean_llm_serve.cost import Budget, BudgetConfig
from lean_llm_serve.store import Store
from lean_llm_serve.wakes import WakeLedger

H = 3600
NOV10 = calendar.timegm((2026, 11, 10, 0, 0, 0))
PASSWORD = "hunter2-app-password"
TO = "admin@example.com"


class Rig:
    """Budget $10 at $1/h (10 pct per hour), alerts to one mock recipient. `hours(n)` advances and evaluates."""

    def __init__(self, store=None, clock=None, sender=None, to=(TO,), delays=(60, 300, 1800)):
        self.clock = clock or FakeClock(wall_start=NOV10)
        self.store = store or Store.open(":memory:")
        self.ledger = WakeLedger(self.store, self.clock)
        self.budget = Budget(self.store, self.clock, BudgetConfig(budget_usd=10.0, fixed_usd=0.0))
        self.sender = sender or MockSender()
        self.cfg = AlertConfig(
            to=to,
            sender_addr="lls@example.com",
            deployment_id="test-1",
            retry_delays_s=delays,
            attempt_deadline_s=5.0,
            kind="mock",
        )
        self.alerts = Alerts(self.store, self.clock, self.cfg, self.sender)
        self.budget.on_stage = self.alerts.on_stage

    def start_wake(self):
        wid = self.ledger.start("cli", None, "P0")
        self.ledger.set_pod(wid, "p", 1.0)

    async def hours(self, n):
        await self.clock.advance(n * H)
        self.budget.evaluate()

    async def settle(self, step=3600, rounds=40):
        """Let delivery tasks finish: real time for the executor, fake time for the retry sleeps."""
        for _ in range(rounds):
            pending = [t for t in self.alerts._tasks.values() if not t.done()]
            if not pending:
                return
            await asyncio.sleep(0.02)
            await self.clock.advance(step)
        raise AssertionError("alert tasks did not finish")

    def rows(self):
        return [dict(r) for r in self.store.conn.execute("SELECT * FROM alerts ORDER BY stage")]


def test_each_stage_sends_one_email_with_stage_estimate_cap_and_how_to_raise_it():
    async def go():
        r = Rig()
        r.start_wake()
        for hrs in (7, 1, 1):
            await r.hours(hrs)
            await r.settle()
        assert [m["Subject"] for m in r.sender.sent] == [
            "[lean-llm-serve] Budget 70% reached (2026-11)",
            "[lean-llm-serve] Budget 85% reached (2026-11)",
            "[lean-llm-serve] Budget 100% reached (2026-11)",
        ]
        warn = r.sender.sent[0]
        body = warn.get_content()
        assert warn["To"] == TO and warn["From"] == "lls@example.com"
        assert "$7.00" in body and "$10.00" in body and "70.0%" in body  # estimate, cap, percentage
        assert "lls budget set <usd>" in body and "top up" in body.lower()
        assert "85% ($8.50)" in body  # what happens next
        assert all(row["sent_at"] for row in r.rows())
        await r.alerts.close()

    run(go())


def test_cap_email_says_pod_termination_in_progress_or_confirmed_s26():
    async def go():
        r = Rig()
        r.start_wake()
        await r.hours(10)  # one jump to 100
        await r.settle()
        body = r.sender.sent[0].get_content()
        assert "GPU pod termination in progress or confirmed" in body and "refused" in body
        await r.alerts.close()

    run(go())


def test_alerts_survive_restart_one_email_per_stage_per_month():
    async def go():
        r = Rig()
        r.start_wake()
        await r.hours(7)
        await r.settle()
        assert len(r.sender.sent) == 1
        await r.alerts.close()
        r2 = Rig(store=r.store, clock=r.clock)  # the service restarted on the same database
        r2.alerts.resume()
        await r2.hours(0)  # boot-time evaluate: the stage is already recorded
        await r2.settle()
        assert r2.sender.sent == []
        await r2.hours(1)  # 85 is new
        await r2.settle()
        assert [m["Subject"][-14:] for m in r2.sender.sent] == ["85% reached (2026-11)"[-14:]]
        await r2.alerts.close()

    run(go())


def test_multi_stage_jump_sends_one_email_for_the_highest_stage_and_records_the_rest_as_covered_s25():
    async def go():
        r = Rig()
        r.start_wake()
        await r.hours(10)
        await r.settle()
        assert len(r.sender.sent) == 1 and "100%" in r.sender.sent[0]["Subject"]
        assert "Also crossed in the same step: 70%, 85%" in r.sender.sent[0].get_content()
        rows = {x["stage"]: x for x in r.rows()}
        assert rows[100]["covered_by"] is None and rows[100]["sent_at"]
        assert rows[70]["covered_by"] == 100 and rows[85]["covered_by"] == 100
        assert rows[70]["sent_at"] is None and rows[70]["attempts"] == 0  # no email of its own
        st = r.alerts.status()
        assert [a["state"] for a in st["alerts"]] == ["sent", "covered", "covered"]
        await r.alerts.close()

    run(go())


def test_no_second_cap_email_after_the_cap_is_raised_and_reached_again_s25():
    async def go():
        r = Rig()
        r.start_wake()
        await r.hours(10)
        await r.settle()
        r.budget.set_budget(40.0)
        r.budget.evaluate()
        await r.hours(25)  # estimate $35 of $40 (87%), then on past it
        await r.hours(10)
        await r.settle()
        stages = [m["Subject"].split()[2] for m in r.sender.sent]
        assert stages == ["100%"]  # the raise never re-arms a stage; the month's later stages were recorded too
        assert r.budget.evaluate().capped
        await r.alerts.close()

    run(go())


def test_a_new_month_re_arms_every_stage():
    async def go():
        r = Rig()
        r.start_wake()
        await r.hours(8)
        await r.settle()
        assert len(r.sender.sent) == 1
        await r.clock.advance(21 * 24 * H)  # December; the open wake is a month-long burn at $1/h
        r.budget.evaluate()
        await r.settle()
        assert {x["month"] for x in r.rows()} == {"2026-11", "2026-12"}
        assert len(r.sender.sent) == 2 and "2026-12" in r.sender.sent[1]["Subject"]
        await r.alerts.close()

    run(go())


def test_failures_are_retried_then_succeed_and_sending_runs_on_the_dedicated_thread():
    async def go():
        r = Rig(sender=MockSender())
        r.sender.fail_next = 2
        r.start_wake()
        await r.hours(7)
        await r.settle()
        row = r.rows()[0]
        assert len(r.sender.sent) == 1 and row["attempts"] == 3 and row["sent_at"] and row["last_error"] == ""
        assert set(r.sender.thread_names) == {"lls-alerts_0"}
        await r.alerts.close()

    run(go())


def test_four_failed_attempts_give_up_and_never_change_admission_or_the_cap(caplog):
    caplog.set_level(logging.INFO)

    async def go():
        r = Rig()
        r.sender.fail_next = 99
        r.start_wake()
        await r.hours(10)
        await r.settle()
        row = r.rows()[-1]  # stage 100; 70 and 85 are covered by it
        assert row["attempts"] == 4 and row["sent_at"] is None and row["last_error"] == "ConnectionRefusedError"
        assert [x["state"] for x in r.alerts.status()["alerts"]][0] == "gave_up"
        assert r.budget.refusal("P0").code == "budget_cap_reached"  # the cap is unaffected by the failed email
        assert r.store.conn.execute("SELECT cap_state FROM meter").fetchone()[0] == "capped"
        await r.alerts.close()

    run(go())
    assert "alert_send_failed stage=100 attempt=1 error=ConnectionRefusedError" in caplog.text
    assert "alert_gave_up stage=100" in caplog.text


def test_a_slow_sender_never_delays_evaluation_or_the_cap():
    class Slow(MockSender):
        def __init__(self):
            super().__init__()
            self.gate = threading.Event()

        def send(self, msg):
            self.gate.wait(10)
            super().send(msg)

    async def go():
        r = Rig(sender=Slow())
        r.start_wake()
        t0 = time.monotonic()
        await r.hours(10)
        assert r.budget.refusal("P1").code == "budget_cap_reached" and time.monotonic() - t0 < 1.0
        assert r.sender.sent == []
        r.sender.gate.set()
        await r.settle()
        assert len(r.sender.sent) == 1
        await r.alerts.close()

    run(go())


def test_a_sender_that_hangs_past_the_attempt_deadline_is_a_failed_attempt():
    class Hang(MockSender):
        def send(self, msg):
            time.sleep(0.3)

    async def go():
        r = Rig(sender=Hang())
        r.alerts.cfg = AlertConfig(**{**r.cfg.__dict__, "attempt_deadline_s": 0.05})
        r.start_wake()
        await r.hours(7)
        for _ in range(20):
            await asyncio.sleep(0.02)
        assert r.rows()[0]["last_error"] == "TimeoutError" and r.rows()[0]["attempts"] >= 1
        await r.alerts.close()

    run(go())


def test_pending_rows_resume_at_boot_after_a_crash_between_recording_and_sending():
    async def go():
        r = Rig()
        r.budget.on_stage = None  # the process died right after the commit: row recorded, nothing sent
        r.start_wake()
        await r.hours(7)
        assert r.rows()[0]["sent_at"] is None and r.sender.sent == []
        r2 = Rig(store=r.store, clock=r.clock)
        r2.alerts.resume()
        await r2.settle()
        assert len(r2.sender.sent) == 1 and r2.rows()[0]["sent_at"]
        r2.alerts.resume()
        await r2.settle()
        assert len(r2.sender.sent) == 1
        await r2.alerts.close()

    run(go())


def test_stage_and_alert_row_are_one_transaction_and_a_failed_record_never_stops_the_cap(caplog):
    r = Rig()
    r.start_wake()
    r.store.conn.execute("DROP TABLE alerts")  # the insert fails: the stage must not be recorded either
    capped = []
    r.budget.on_cap = lambda: capped.append(1)
    r.clock._now += 12 * H
    snap = r.budget.evaluate()  # does not raise (S25)
    assert snap.capped and capped == [1]  # on_cap (pod termination) still fires
    assert r.budget.refusal("P0").code == "budget_cap_reached"
    assert r.store.conn.execute("SELECT stage FROM meter").fetchone()[0] == 0
    assert r.store.conn.in_transaction is False
    assert "stage_record_failed stage=100 error=OperationalError" in caplog.text


def test_cli_alerts_status_is_ok_with_a_smtp_user_and_password_file(sockdir):
    env = {
        **BASE_ENV,
        "AUTH_MODE": "keys",
        "DATA_DIR": sockdir,
        "ALERT_EMAIL_TO": TO,
        "ALERT_EMAIL_FROM": "lls@example.com",
        "SMTP_HOST": "smtp.example.com",
        "SMTP_USER": "u",
        "SMTP_PASSWORD_FILE": os.path.join(sockdir, "pw"),
    }
    code, out, _ = lls(env, "alerts", "status")  # the CLI never reads the password file
    assert code == 0 and "alerts: ok" in out


def test_alerts_off_when_the_recipient_is_empty():
    async def go():
        r = Rig(to=())
        r.start_wake()
        await r.hours(10)
        await r.settle()
        assert r.sender.sent == [] and r.alerts.status()["state"] == "off"
        assert [x["stage"] for x in r.rows()] == [70, 85, 100]  # still recorded
        assert (await r.alerts.send_test()) == {"sent": False, "error": "off"}
        await r.alerts.close()

    run(go())


def test_logs_and_status_carry_no_password_or_full_address(caplog):
    class Leaky(MockSender):
        def send(self, msg):
            raise RuntimeError(f"535 bad login {PASSWORD} for {TO}")

    caplog.set_level(logging.DEBUG)

    async def go():
        r = Rig(sender=Leaky())
        r.start_wake()
        await r.hours(7)
        await r.settle()
        out = json.dumps(r.alerts.status())
        assert PASSWORD not in out and TO not in out and "a***@example.com" in out
        await r.alerts.close()

    run(go())
    assert PASSWORD not in caplog.text and TO not in caplog.text and "RuntimeError" in caplog.text


def test_successful_send_logs_only_a_masked_recipient(caplog):
    caplog.set_level(logging.INFO)

    async def go():
        r = Rig()
        r.start_wake()
        await r.hours(7)
        await r.settle()
        await r.alerts.close()

    run(go())
    assert "alert_sent stage=70 to=a***@example.com" in caplog.text and TO not in caplog.text


def test_mask_address():
    assert mask_address("alice@example.com") == "a***@example.com" and mask_address("junk") == "***"


def test_message_has_no_prompt_key_or_key_id_and_header_injection_is_impossible():
    cfg = AlertConfig(to=(TO,), sender_addr="lls@example.com", deployment_id="test-1")
    row = {"stage": 70, "month": "2026-11", "estimate_usd": 7.0, "budget_usd": 10.0}
    msg = build_message(cfg, row, [])
    assert set(msg.keys()) == {"Subject", "From", "To", "Content-Type", "MIME-Version", "Content-Transfer-Encoding"}
    bad = AlertConfig(to=("a@example.com\r\nBcc: x@example.com",), sender_addr="lls@example.com")
    with pytest.raises(ValueError):  # the email library itself refuses CR/LF in a header value
        build_message(bad, row, [])


@pytest.mark.parametrize(
    "var,val",
    [
        ("ALERT_EMAIL_TO", "a@example.com\r\nBcc: x@example.com"),
        ("ALERT_EMAIL_FROM", "Evil <a@example.com>"),
        ("ALERT_EMAIL_TO", "not-an-address"),
        ("ALERT_EMAIL_FROM", "a@example.com,b@example.com"),
        ("ALERT_EMAIL_TO", "a@exam\u2028ple.com"),
        ("ALERT_EMAIL_TO", "jos\u00e9@example.com"),
        ("ALERT_EMAIL_TO", "a@b@example.com"),
    ],
)
def test_config_rejects_bad_addresses(var, val):
    with pytest.raises(ConfigError, match=var):
        make_settings(**{var: val})


def test_startup_refuses_a_password_file_readable_by_group_or_other(tmp_path):
    f = tmp_path / "smtp_pw"
    f.write_text(PASSWORD)
    f.chmod(0o644)
    s = make_settings(
        ALERT_SENDER="smtp",
        ALERT_EMAIL_TO=TO,
        SMTP_HOST="127.0.0.1",
        ALERT_EMAIL_FROM="l@example.com",
        SMTP_USER="u",
        SMTP_PASSWORD_FILE=str(f),
    )
    with pytest.raises(ConfigError) as exc:
        create_app(s)
    assert PASSWORD not in str(exc.value)
    f.chmod(0o600)
    assert create_app(s).state.alerts.cfg.state == "ok"


def test_misconfigured_when_smtp_settings_are_missing_service_still_builds():
    s = make_settings(ALERT_SENDER="smtp", ALERT_EMAIL_TO=TO)
    app = create_app(s)
    assert app.state.alerts.status()["state"] == "misconfigured" and any("misconfigured" in w for w in s.warnings)


def test_admin_usage_reports_alert_status(tmp_path):
    from conftest import P0, SyncClient

    app = create_app(make_settings(ALERT_EMAIL_TO=TO))
    body = SyncClient(app).get("/admin/usage", headers=P0).json()
    assert body["alerts"]["state"] == "ok" and body["alerts"]["to"] == ["a***@example.com"]


# -- CLI ---------------------------------------------------------------------------------------------------


@pytest.fixture
def sockdir():
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="lls") as d:
        yield d


def lls(env, *argv):
    out, err = io.StringIO(), io.StringIO()
    return cli.main(list(argv), env=env, out=out, err=err), out.getvalue(), err.getvalue()


def test_cli_alerts_status_shows_records_masked(sockdir):
    env = {**BASE_ENV, "AUTH_MODE": "keys", "DATA_DIR": sockdir, "ALERT_EMAIL_TO": TO}
    store = Store.open(os.path.join(sockdir, "lls.db"))
    store.conn.execute(
        "INSERT INTO alerts (month, stage, crossed_at, estimate_usd, budget_usd, attempts, last_error)"
        " VALUES ('2026-11', 70, 1, 7, 10, 4, 'SMTPAuthenticationError')"
    )
    store.close()
    code, out, _ = lls(env, "alerts", "status")
    assert code == 0 and "alerts: ok" in out and "a***@example.com" in out and TO not in out
    assert "70%" in out and "gave_up" in out and "SMTPAuthenticationError" in out
    code, out, _ = lls(env, "alerts", "status", "--json")
    assert json.loads(out)["alerts"][0]["state"] == "gave_up"


def test_cli_alerts_test_goes_through_the_admin_socket_and_exits_1_on_failure(sockdir):
    env = {**BASE_ENV, "AUTH_MODE": "keys", "DATA_DIR": sockdir, "ALERT_EMAIL_TO": TO}
    app = create_app(make_settings(AUTH_MODE="keys", ALERT_EMAIL_TO=TO), store=Store.open(":memory:"))
    sender = app.state.alerts.sender
    path = os.path.join(sockdir, "admin.sock")

    async def go():
        srv = await admin_socket.serve(
            path, admin_socket.commands(app.state.host, app.state.budget, app.state.alerts), lambda a, d: None
        )
        ok = await asyncio.to_thread(lls, env, "alerts", "test")
        sender.fail_next = 1
        bad = await asyncio.to_thread(lls, env, "alerts", "test")
        srv.close()
        await app.state.alerts.close()
        return ok, bad

    ok, bad = run(go())
    assert ok[0] == 0 and json.loads(ok[1]) == {"sent": True, "to": ["a***@example.com"]}
    assert len(sender.sent) == 1 and sender.sent[0]["Subject"] == "[lean-llm-serve] Test alert (test-1)"
    assert bad[0] == 1 and json.loads(bad[1]) == {"sent": False, "error": "ConnectionRefusedError"}
    assert app.state.store.conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0  # a test is not a stage


# -- SMTP against a loopback stub (no real mail, ever) -----------------------------------------------------


class StubSmtp(threading.Thread):
    """Minimal SMTP server on 127.0.0.1. Records commands, any password sent, and delivered messages."""

    def __init__(self, tls_ctx=None, offer_starttls=True, implicit_tls=False, endless_greeting=False):
        super().__init__(daemon=True)
        self.tls_ctx, self.offer, self.implicit, self.endless = tls_ctx, offer_starttls, implicit_tls, endless_greeting
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        self.commands, self.passwords, self.messages = [], [], []
        self.start()

    def run(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            try:
                self.session(conn)
            except (OSError, ssl.SSLError):
                pass
            finally:
                conn.close()

    def session(self, conn):
        conn.settimeout(5)
        if self.implicit:
            conn = self.tls_ctx.wrap_socket(conn, server_side=True)
        f = conn.makefile("rwb")

        def say(line):
            f.write(line.encode() + b"\r\n")
            f.flush()

        if self.endless:
            for _ in range(100):
                say("220-hello")
                time.sleep(0.2)
            return
        say("220 stub ready")
        while True:
            line = f.readline().decode().strip()
            if not line:
                return
            verb = line.split()[0].upper()
            self.commands.append(verb)
            if verb == "EHLO":
                say("250-stub")
                if self.offer and not isinstance(conn, ssl.SSLSocket) and not self.implicit:
                    say("250-STARTTLS")
                say("250 AUTH PLAIN")
            elif verb == "STARTTLS":
                say("220 go")
                conn = self.tls_ctx.wrap_socket(conn, server_side=True)
                f = conn.makefile("rwb")
            elif verb == "AUTH":
                self.passwords.append(base64.b64decode(line.split()[-1]).split(b"\0")[-1].decode())
                say("235 ok")
            elif verb == "DATA":
                say("354 go")
                data = b""
                while not data.endswith(b"\r\n.\r\n"):
                    data += f.readline()
                self.messages.append(data.decode())
                say("250 queued")
            elif verb == "QUIT":
                say("221 bye")
                return
            else:
                say("250 ok")

    def stop(self):
        self.srv.close()


@pytest.fixture
def certs(tmp_path):
    if not shutil.which("openssl"):
        pytest.skip("openssl not available")
    crt, key = tmp_path / "c.pem", tmp_path / "k.pem"
    r = subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "2",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1,DNS:localhost",
            "-keyout",
            str(key),
            "-out",
            str(crt),
        ],
        capture_output=True,
    )
    if r.returncode:
        pytest.skip("openssl cannot make a test certificate")
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(crt, key)
    return server, ssl.create_default_context(cafile=str(crt))


def msg():
    return build_message(
        AlertConfig(to=(TO,), sender_addr="lls@example.com", deployment_id="test-1"),
        {"stage": 70, "month": "2026-11", "estimate_usd": 7.0, "budget_usd": 10.0},
        [],
    )


def test_smtp_starttls_with_a_verifying_context_logs_in_and_delivers(certs):
    server_ctx, client_ctx = certs
    stub = StubSmtp(tls_ctx=server_ctx)
    SmtpSender("127.0.0.1", stub.port, "starttls", "u", PASSWORD, 5, ssl_context=client_ctx).send(msg())
    assert stub.commands.index("STARTTLS") < stub.commands.index("AUTH") and stub.passwords == [PASSWORD]
    assert "Subject: [lean-llm-serve] Budget 70% reached (2026-11)" in stub.messages[0]
    stub.stop()


def test_smtp_implicit_tls_delivers(certs):
    server_ctx, client_ctx = certs
    stub = StubSmtp(tls_ctx=server_ctx, implicit_tls=True)
    SmtpSender("127.0.0.1", stub.port, "ssl", "u", PASSWORD, 5, ssl_context=client_ctx).send(msg())
    assert len(stub.messages) == 1
    stub.stop()


def test_smtp_fails_without_starttls_and_never_sends_the_password_s22(certs):
    server_ctx, client_ctx = certs
    stub = StubSmtp(tls_ctx=server_ctx, offer_starttls=False)
    with pytest.raises(Exception) as exc:
        SmtpSender("127.0.0.1", stub.port, "starttls", "u", PASSWORD, 5, ssl_context=client_ctx).send(msg())
    assert type(exc.value).__name__ == "SMTPNotSupportedError"
    assert stub.passwords == [] and "AUTH" not in stub.commands and "DATA" not in stub.commands
    stub.stop()


def test_smtp_default_context_rejects_an_untrusted_certificate_before_login(certs):
    server_ctx, _ = certs
    stub = StubSmtp(tls_ctx=server_ctx)
    with pytest.raises(ssl.SSLError):  # the stub's self-signed cert is not in the system trust store
        SmtpSender("127.0.0.1", stub.port, "starttls", "u", PASSWORD, 5).send(msg())
    assert stub.passwords == [] and "AUTH" not in stub.commands
    stub.stop()


def test_smtp_overall_deadline_cuts_a_server_that_trickles_forever():
    stub = StubSmtp(endless_greeting=True)  # every socket read succeeds quickly, so only the deadline can stop it
    t0 = time.monotonic()
    with pytest.raises(OSError):  # SMTPServerDisconnected or a reset: the shutdown cut the read
        SmtpSender("127.0.0.1", stub.port, "starttls", "", "", 5, deadline_s=0.5).send(msg())
    assert time.monotonic() - t0 < 4
    stub.stop()


def test_smtp_sender_repr_hides_the_password():
    assert PASSWORD not in repr(SmtpSender("h", 587, "starttls", "u", PASSWORD, 5))


def test_smtp_end_to_end_through_alerts_with_the_stub(certs, tmp_path):
    server_ctx, client_ctx = certs
    stub = StubSmtp(tls_ctx=server_ctx)

    async def go():
        sender = SmtpSender("127.0.0.1", stub.port, "starttls", "u", PASSWORD, 5, ssl_context=client_ctx)
        r = Rig(sender=sender)
        r.start_wake()
        await r.hours(7)
        await r.settle()
        await r.alerts.close()
        return r.rows()[0]

    row = run(go())
    assert row["sent_at"] and len(stub.messages) == 1 and stub.passwords == [PASSWORD]
    stub.stop()


def test_deployment_id_charset_keeps_headers_safe():
    with pytest.raises(ConfigError, match="DEPLOYMENT_ID"):
        make_settings(DEPLOYMENT_ID="x\r\nBcc: y")


def test_build_alerts_uses_the_mock_sender_in_test_mode_and_the_smtp_sender_otherwise():
    st = Store.open(":memory:")
    assert isinstance(build_alerts(make_settings(), st, FakeClock()).sender, MockSender)
    s = make_settings(ALERT_SENDER="smtp", SMTP_HOST="h")
    assert isinstance(build_alerts(s, st, FakeClock()).sender, SmtpSender)

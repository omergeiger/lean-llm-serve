"""Budget email alerts (FR-34, design 7.2, T35, T36, S22, S25, S26).

Flow: `Budget.evaluate` inserts the `alerts` rows in the same transaction that raises the stage, then calls
`Alerts.on_stage`, which only starts a delivery task. Delivery runs on a dedicated single-thread executor with an
overall per-attempt deadline; a failure is logged (stage and error class only) and retried with
ALERT_RETRY_DELAYS_S (4 attempts in all), then `alert_gave_up`. Nothing on the request path awaits any of it, and
no exception from here reaches the cap logic. Pending rows of the current month resume at boot.

Secrets: the SMTP password is read once from its 0400 file, never logged and never in an error. Logs and status
show the recipient only masked (`a***@example.com`). The body is a fixed template: no prompts, keys or key ids.
Stdlib only: smtplib, ssl, email.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import smtplib
import socket
import ssl
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from typing import Any, Protocol

from .clock import Clock
from .config import Settings, read_secret_file
from .cost import month_bounds
from .store import Store

log = logging.getLogger("lean_llm_serve.alerts")


def mask_address(addr: str) -> str:
    """`alice@example.com` -> `a***@example.com`: enough to recognise the mailbox, not to harvest it."""
    local, _, domain = addr.strip().rpartition("@")
    return f"{local[:1]}***@{domain}" if local and domain else "***"


@dataclass(frozen=True)
class AlertConfig:
    to: tuple[str, ...] = ()
    sender_addr: str = ""
    deployment_id: str = ""
    warn_pct: int = 70
    cutoff_pct: int = 85
    cap_pct: int = 100
    retry_delays_s: tuple[int, ...] = (60, 300, 1800)
    attempt_deadline_s: float = 60.0
    # sender settings, for the `misconfigured` check only (the sender object holds the live values)
    kind: str = "smtp"
    smtp_host: str = ""
    smtp_user: str = ""
    smtp_password_set: bool = False

    @property
    def max_attempts(self) -> int:
        return len(self.retry_delays_s) + 1

    @property
    def state(self) -> str:
        """off (no recipient) | misconfigured | ok."""
        if not self.to:
            return "off"
        if self.kind == "smtp" and not (self.smtp_host and self.sender_addr and (self.smtp_password_set or not self.smtp_user)):
            return "misconfigured"
        return "ok"


class Sender(Protocol):
    def send(self, msg: EmailMessage) -> None:
        """Deliver or raise. Blocking: always called on the alert executor thread."""


class MockSender:
    """Test sender (ALERT_SENDER=mock, LLS_TEST_MODE=1 only): records messages, can be told to fail."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []
        self.fail_next = 0
        self.thread_names: list[str] = []

    def send(self, msg: EmailMessage) -> None:
        self.thread_names.append(threading.current_thread().name)
        if self.fail_next > 0:
            self.fail_next -= 1
            raise ConnectionRefusedError("mock failure")
        self.sent.append(msg)


class _Tracked:
    """Reports the connected socket so the sender's deadline timer can shut it down (smtplib offers no overall timeout)."""

    def __init__(self, *args: Any, on_sock: Any, **kw: Any) -> None:
        self._on_sock = on_sock
        super().__init__(*args, **kw)

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        sock = super()._get_socket(host, port, timeout)  # type: ignore[misc]
        self._on_sock(sock)
        return sock  # type: ignore[no-any-return]


class _TrackedSmtp(_Tracked, smtplib.SMTP):
    pass


class _TrackedSmtpSsl(_Tracked, smtplib.SMTP_SSL):
    pass


class SmtpSender:
    """stdlib smtplib. STARTTLS (port 587) or implicit TLS (465); both use a verifying context. Never plaintext (S22).

    A server without STARTTLS fails the attempt before any login (smtplib raises SMTPNotSupportedError), so the
    password is never sent in clear. `deadline_s` bounds the whole attempt, not just each socket operation.
    """

    def __init__(
        self,
        host: str,
        port: int,
        security: str,
        user: str,
        password: str,
        timeout_s: float,
        deadline_s: float | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self.host, self.port, self.security, self.user = host, port, security, user
        self._password = password
        self.timeout_s = timeout_s
        self.deadline_s = deadline_s if deadline_s is not None else 3 * timeout_s
        self.ctx = ssl_context or ssl.create_default_context()

    def __repr__(self) -> str:  # never show the password
        return f"SmtpSender({self.host}:{self.port}, {self.security})"

    def send(self, msg: EmailMessage) -> None:
        smtp: smtplib.SMTP | None = None
        socks: list[socket.socket] = []
        expired = threading.Event()

        def abort(sock: socket.socket) -> None:  # unblock whatever socket call the thread is in
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

        def on_sock(sock: socket.socket) -> None:
            socks.append(sock)
            if expired.is_set():
                abort(sock)

        def deadline() -> None:
            expired.set()
            for sock in socks:
                abort(sock)

        timer = threading.Timer(self.deadline_s, deadline)  # started before connect: the greeting read is covered
        timer.daemon = True
        timer.start()
        try:
            if self.security == "ssl":
                smtp = _TrackedSmtpSsl(self.host, self.port, timeout=self.timeout_s, context=self.ctx, on_sock=on_sock)
            else:
                smtp = _TrackedSmtp(self.host, self.port, timeout=self.timeout_s, on_sock=on_sock)
            smtp.ehlo()
            if self.security == "starttls":
                smtp.starttls(context=self.ctx)  # raises SMTPNotSupportedError if the server lacks STARTTLS
                smtp.ehlo()
            if self.user:
                smtp.login(self.user, self._password)
            smtp.send_message(msg)
        finally:
            timer.cancel()
            if smtp is not None:
                with contextlib.suppress(Exception):
                    smtp.quit()
                with contextlib.suppress(Exception):
                    smtp.close()


# -- message --------------------------------------------------------------------------------------------


def _usd(v: float) -> str:
    return f"${v:,.2f}"


def build_message(cfg: AlertConfig, row: Any, covered: list[int]) -> EmailMessage:
    """Fixed template (T35): stage, estimate, cap, what happens next, how to raise the cap. No request data."""
    stage, month = int(row["stage"]), row["month"]
    est, budget = float(row["estimate_usd"]), float(row["budget_usd"])
    pct = est / budget * 100 if budget > 0 else float("inf")

    def dollars(p: int) -> str:
        return _usd(budget * p / 100)

    if stage >= cfg.cap_pct:
        now = (
            "All new generation is refused (budget_cap_reached) for every tier. GPU pod termination in progress "
            "or confirmed (check `lls engine status`). The gateway stays up."
        )
        nxt = f"The budget resets on the 1st of next month (UTC). This is the last stage of the month ({dollars(cfg.cap_pct)})."
    elif stage >= cfg.cutoff_pct:
        now = "Invited (P1) users are now refused with budget_cap_reached. Admin (P0) requests continue."
        nxt = f"At {cfg.cap_pct}% ({dollars(cfg.cap_pct)}) all generation is refused and the GPU pod is terminated."
    else:
        now = "Nothing is blocked yet."
        nxt = (
            f"At {cfg.cutoff_pct}% ({dollars(cfg.cutoff_pct)}) invited (P1) users are refused; "
            f"at {cfg.cap_pct}% ({dollars(cfg.cap_pct)}) all generation is refused."
        )
    lines = [
        f"Budget stage {stage}% reached for {month} (UTC), deployment {cfg.deployment_id}.",
        "",
        f"Month-to-date estimate: {_usd(est)}",
        f"Cap (this month's budget): {_usd(budget)} ({pct:.1f}% used)",
        "",
        f"What is happening: {now}",
        f"What happens next: {nxt}",
        "",
        "To raise the cap: top up the GPU provider credit, then run on the gateway:",
        "    lls budget set <usd>",
        "The new cap applies to this month only. Raising it does not re-send this email, and a stage already "
        "reached this month is not announced again.",
    ]
    if covered:
        lines += ["", "Also crossed in the same step: " + ", ".join(f"{c}%" for c in sorted(covered)) + "."]
    msg = EmailMessage(policy=SMTP_POLICY)
    msg["Subject"] = f"[lean-llm-serve] Budget {stage}% reached ({month})"
    msg["From"] = cfg.sender_addr
    msg["To"] = ", ".join(cfg.to)
    msg.set_content("\n".join(lines) + "\n")
    return msg


def build_test_message(cfg: AlertConfig) -> EmailMessage:
    msg = EmailMessage(policy=SMTP_POLICY)
    msg["Subject"] = f"[lean-llm-serve] Test alert ({cfg.deployment_id})"
    msg["From"] = cfg.sender_addr
    msg["To"] = ", ".join(cfg.to)
    msg.set_content("This is a test of the budget alert email path. No action needed.\n")
    return msg


# -- the alert service -------------------------------------------------------------------------------------


class Alerts:
    def __init__(self, store: Store, clock: Clock, cfg: AlertConfig, sender: Sender) -> None:
        self.db, self.clock, self.cfg, self.sender = store.conn, clock, cfg, sender
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="lls-alerts")
        self._tasks: dict[int, asyncio.Task[None]] = {}

    @property
    def enabled(self) -> bool:
        return self.cfg.state == "ok"

    # -- hooks ---------------------------------------------------------------------------------------------

    def on_stage(self, crossing: Any = None) -> None:
        """`Budget.on_stage`: wake delivery. Never blocks, never raises into the cap logic."""
        self.resume()

    def resume(self) -> None:
        """Start a delivery task for every pending row of this UTC month (boot, and after each new stage)."""
        if not self.enabled:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # no loop (CLI context): the next service boot resumes the row
        month = month_bounds(self.clock.wall())[0]
        for r in self.db.execute(
            "SELECT stage FROM alerts WHERE month = ? AND sent_at IS NULL AND covered_by IS NULL AND attempts < ?",
            (month, self.cfg.max_attempts),
        ).fetchall():
            stage = r["stage"]
            task = self._tasks.get(stage)
            if task is None or task.done():
                self._tasks[stage] = loop.create_task(self._deliver(month, stage))

    async def close(self) -> None:
        tasks = list(self._tasks.values())
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.executor.shutdown(wait=False, cancel_futures=True)

    # -- delivery --------------------------------------------------------------------------------------------

    async def _send(self, msg: EmailMessage) -> None:
        loop = asyncio.get_running_loop()
        await asyncio.wait_for(loop.run_in_executor(self.executor, self.sender.send, msg), self.cfg.attempt_deadline_s)

    async def _deliver(self, month: str, stage: int) -> None:
        try:
            while True:
                row = self.db.execute("SELECT * FROM alerts WHERE month = ? AND stage = ?", (month, stage)).fetchone()
                if row is None or row["sent_at"] is not None or row["attempts"] >= self.cfg.max_attempts:
                    return
                covered = [
                    r[0] for r in self.db.execute("SELECT stage FROM alerts WHERE month = ? AND covered_by = ?", (month, stage))
                ]
                err = ""
                try:
                    await self._send(build_message(self.cfg, row, covered))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # the class name only: server replies may echo addresses or credentials
                    err = type(exc).__name__
                attempts = row["attempts"] + 1
                if not err:
                    self.db.execute(
                        "UPDATE alerts SET sent_at = ?, attempts = ?, last_error = '' WHERE month = ? AND stage = ?",
                        (int(self.clock.wall()), attempts, month, stage),
                    )
                    log.info("alert_sent stage=%s to=%s", stage, ",".join(mask_address(a) for a in self.cfg.to))
                    return
                self.db.execute(
                    "UPDATE alerts SET attempts = ?, last_error = ? WHERE month = ? AND stage = ?", (attempts, err, month, stage)
                )
                log.warning("alert_send_failed stage=%s attempt=%s error=%s", stage, attempts, err)
                if attempts >= self.cfg.max_attempts:
                    log.error("alert_gave_up stage=%s error=%s", stage, err)
                    return
                await self.clock.sleep(self.cfg.retry_delays_s[attempts - 1])
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # e.g. a database error: nothing here may reach the request path
            log.error("alert_task_failed stage=%s error=%s", stage, type(exc).__name__)

    async def send_test(self) -> dict[str, Any]:
        """`lls alerts test`: one test email through the same sender and executor. No `alerts` row, no retry."""
        if not self.enabled:
            return {"sent": False, "error": self.cfg.state}
        try:
            await self._send(build_test_message(self.cfg))
        except Exception as exc:
            log.warning("alert_test_failed error=%s", type(exc).__name__)
            return {"sent": False, "error": type(exc).__name__}
        log.info("alert_test_sent to=%s", ",".join(mask_address(a) for a in self.cfg.to))
        return {"sent": True, "to": [mask_address(a) for a in self.cfg.to]}

    # -- status ------------------------------------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        return alerts_status(self.db, self.cfg, self.clock.wall())


def alerts_status(db: Any, cfg: AlertConfig, wall: float, limit: int = 12) -> dict[str, Any]:
    """Read-only view (also used by the CLI straight from the database): config state plus the latest rows."""
    rows = []
    for r in db.execute("SELECT * FROM alerts ORDER BY month DESC, stage DESC LIMIT ?", (limit,)).fetchall():
        if r["covered_by"] is not None:
            state = "covered"
        elif r["sent_at"] is not None:
            state = "sent"
        elif r["attempts"] >= cfg.max_attempts:
            state = "gave_up"
        else:
            state = "pending"
        rows.append(
            {
                "month": r["month"],
                "stage": r["stage"],
                "state": state,
                "attempts": r["attempts"],
                "last_error": r["last_error"],
                "crossed_at": r["crossed_at"],
                "sent_at": r["sent_at"],
                "covered_by": r["covered_by"],
            }
        )
    return {
        "state": cfg.state,
        "sender": cfg.kind,
        "to": [mask_address(a) for a in cfg.to],
        "month": month_bounds(wall)[0],
        "alerts": rows,
    }


# -- wiring -------------------------------------------------------------------------------------------------


def alert_config(settings: Settings, *, password_set: bool | None = None) -> AlertConfig:
    delays = settings.alert_retry_delays_s or (60, 300, 1800)
    return AlertConfig(
        to=settings.alert_email_to,
        sender_addr=(settings.alert_email_from[0] if settings.alert_email_from else ""),
        deployment_id=settings.deployment_id,
        warn_pct=settings.budget_warn_pct,
        cutoff_pct=settings.budget_p1_cutoff_pct,
        cap_pct=settings.budget_cap_pct,
        retry_delays_s=tuple(delays),
        attempt_deadline_s=float(3 * settings.smtp_timeout_s),
        kind=settings.alert_sender,
        smtp_host=settings.smtp_host,
        smtp_user=settings.smtp_user,
        smtp_password_set=bool(settings.smtp_password_file) if password_set is None else password_set,
    )


def build_alerts(settings: Settings, store: Store, clock: Clock, sender: Sender | None = None) -> Alerts:
    """From settings. A password file readable by group or other (or unreadable) fails startup (S22, ConfigError)."""
    password = ""
    if settings.alert_sender == "smtp" and settings.smtp_password_file:
        password = read_secret_file(settings.smtp_password_file, "SMTP_PASSWORD_FILE")
    cfg = alert_config(settings, password_set=bool(password))
    if cfg.sender_addr == "" and cfg.kind == "mock":
        cfg = replace(cfg, sender_addr="lls@localhost")
    if sender is None:
        sender = (
            MockSender()
            if settings.alert_sender == "mock"
            else SmtpSender(
                settings.smtp_host,
                settings.smtp_port,
                settings.smtp_security,
                settings.smtp_user,
                password,
                float(settings.smtp_timeout_s),
            )
        )
    return Alerts(store, clock, cfg, sender)

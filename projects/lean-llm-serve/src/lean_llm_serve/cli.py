"""`lls`: operator CLI (argparse, stdlib only). Runs against the same SQLite file as the service.

Step 2 ships `lls keys ...`, step 5 `lls usage`, step 7 `lls content`, step 8 `lls budget show|set` and
`lls engine wake|sleep|status` (the latter talk to the running service over the admin socket). Step 9 adds
`lls alerts status` (reads the database) and `lls alerts test` (admin socket).
A new key's secret is printed once, on stdout;
it is stored only as a hash and cannot be shown again.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import TextIO

from . import admin_socket
from .alerts import alert_config, alerts_status
from .app import admin_socket_path, database_path
from .auth import KeyManagementError, KeyStore
from .clock import RealClock
from .config import ConfigError, load_settings
from .cost import Budget, BudgetConfig
from .store import Store
from .store.retention import checkpoint
from .wakes import WakeLedger, parse_day


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lls", description="lean-llm-serve operator CLI")
    sub = p.add_subparsers(dest="group", required=True)
    keys = sub.add_parser("keys", help="manage API keys").add_subparsers(dest="action", required=True)

    def quotas(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--req-per-min", type=int, help="requests per minute override")
        sp.add_argument("--tokens-per-day", type=int, help="tokens per UTC day override")

    c = keys.add_parser("create", help="create a key; the secret is shown once")
    c.add_argument("name", help="1-32 characters of [A-Za-z0-9_-]")
    c.add_argument("--tier", choices=("P0", "P1"), required=True)
    quotas(c)
    keys.add_parser("list", help="list keys (never shows secrets)")
    s = keys.add_parser("set", help="change a key's quota overrides")
    s.add_argument("name")
    quotas(s)
    r = keys.add_parser("revoke", help="revoke a key (refused within 30 s)")
    r.add_argument("name")
    keys.add_parser("export", help="print names, tiers and hashes as JSON (no secrets)")
    u = sub.add_parser("usage", help="per-key usage, GPU seconds, wakes and awake time for a UTC day")
    u.add_argument("--day", help="YYYY-MM-DD (default: today, UTC)")
    u.add_argument("--json", action="store_true", help="print JSON")
    content = sub.add_parser("content", help="read or purge stored P0 request content").add_subparsers(
        dest="action", required=True
    )
    g = content.add_parser("get", help="print one request's content by id, or a time range as JSON lines")
    g.add_argument("id", nargs="?", help="request id (decimal) or chatcmpl- id")
    g.add_argument("--since", help="ISO UTC date or datetime")
    g.add_argument("--until", help="ISO UTC date or datetime, exclusive (range at most 31 days)")
    d = content.add_parser("purge", help="delete content by id or older than a time")
    d.add_argument("id", nargs="?", help="request id (decimal) or chatcmpl- id")
    d.add_argument("--before", help="ISO UTC date or datetime")
    bud = sub.add_parser("budget", help="month-to-date cost estimate and cap").add_subparsers(dest="action", required=True)
    b = bud.add_parser("show", help="estimate, budget, stage and cap state for this UTC month")
    b.add_argument("--json", action="store_true", help="print JSON")
    bs = bud.add_parser("set", help="set this month's budget in USD (audited); next month starts from BUDGET_MONTHLY_USD")
    bs.add_argument("usd", type=float)
    eng = sub.add_parser("engine", help="power the GPU engine host via the running service").add_subparsers(
        dest="action", required=True
    )
    for name, text in (
        ("wake", "start the engine host (refused at the budget cap)"),
        ("sleep", "drain and terminate the engine host"),
        ("status", "engine state and budget stage"),
    ):
        eng.add_parser(name, help=text)
    al = sub.add_parser("alerts", help="budget email alerts").add_subparsers(dest="action", required=True)
    al.add_parser("test", help="send a test email through the running service")
    a = al.add_parser("status", help="alert settings state (recipient masked) and recent alert records")
    a.add_argument("--json", action="store_true", help="print JSON")
    return p


class CliError(Exception):
    pass


_CHATCMPL_RE = re.compile(r"chatcmpl-[0-9a-f]{24}")
_DECIMAL_RE = re.compile(r"[0-9]{1,18}")


def _ts(text: str, flag: str) -> int:
    try:
        d = datetime.datetime.fromisoformat(text)
    except ValueError:
        raise CliError(f"{flag} must be an ISO UTC date or datetime") from None
    if d.tzinfo is not None:
        d = d.astimezone(datetime.UTC)
    return int(d.replace(tzinfo=datetime.UTC).timestamp())


def _id_clause(ident: str) -> tuple[str, str | int]:
    if _CHATCMPL_RE.fullmatch(ident):
        return "response_id = ?", ident
    if _DECIMAL_RE.fullmatch(ident):
        return "request_id = ?", int(ident)
    raise CliError("id must be a decimal request id or a chatcmpl- id")


def _content_row(r: object) -> dict:
    return {
        "request_id": r["request_id"],  # type: ignore[index]
        "response_id": r["response_id"],  # type: ignore[index]
        "ts": datetime.datetime.fromtimestamp(r["ts"], datetime.UTC).isoformat(),  # type: ignore[index]
        "key_id": r["key_id"],  # type: ignore[index]
        "messages": json.loads(r["messages"]),  # type: ignore[index]
        "completion": r["completion"],  # type: ignore[index]
    }


def _audit(store: Store, clock: RealClock, action: str, detail: str) -> None:
    store.conn.execute(
        "INSERT INTO audit (ts, actor, action, detail) VALUES (?, 'cli', ?, ?)", (int(clock.wall()), action, detail)
    )


def _content(args: argparse.Namespace, store: Store, out: TextIO, err: TextIO) -> int:
    clock, db = RealClock(), store.conn
    if args.action == "get":
        if args.id:
            if args.since or args.until:
                raise CliError("give an id or --since/--until, not both")
            clause, val = _id_clause(args.id)
            rows = db.execute(f"SELECT * FROM content WHERE {clause}", (val,)).fetchall()
            detail = f"id={args.id}"
        else:
            if not (args.since and args.until):
                raise CliError("give an id, or both --since and --until")
            lo, hi = _ts(args.since, "--since"), _ts(args.until, "--until")
            if not 0 < hi - lo <= 31 * 86400:
                raise CliError("range must be positive and at most 31 days")
            rows = db.execute("SELECT * FROM content WHERE ts >= ? AND ts < ? ORDER BY ts, request_id", (lo, hi)).fetchall()
            detail = f"range={args.since}..{args.until}"
        _audit(store, clock, "content_get", f"{detail} rows={len(rows)}")
        if args.id and not rows:
            print("not found", file=err)
            return 1
        for r in rows:
            out.write(json.dumps(_content_row(r)) + "\n")
        return 0
    # purge
    if bool(args.id) == bool(args.before):
        raise CliError("give an id or --before")
    if args.id:
        clause, val = _id_clause(args.id)
        n = db.execute(f"DELETE FROM content WHERE {clause}", (val,)).rowcount
        detail = f"id={args.id}"
    else:
        n = db.execute("DELETE FROM content WHERE ts < ?", (_ts(args.before, "--before"),)).rowcount
        detail = f"before={args.before}"
    _audit(store, clock, "content_purge", f"{detail} rows={n}")
    checkpoint(db)
    print(n, file=out)
    return 0


def _usage(args: argparse.Namespace, settings: object, store: Store, out: TextIO) -> None:
    rep = WakeLedger(store, RealClock()).report(args.day, settings.p1_awake_allowance_min_per_day * 60)  # type: ignore[attr-defined]
    if args.json:
        json.dump(rep, out, indent=2)
        out.write("\n")
        return
    print(f"usage for {rep['day']} (UTC)", file=out)
    print(f"{'NAME':<34}{'TIER':<6}{'REQS':<8}{'TOKENS':<10}{'GPU_S':<10}WAKES", file=out)
    for k in rep["keys"]:
        print(f"{k['name']:<34}{k['tier']:<6}{k['requests']:<8}{k['tokens']:<10}{k['gpu_s']:<10.1f}{k['wakes']}", file=out)
    a = rep["awake"]
    print(f"awake: P0 {a['p0_s']:.0f} s, P1-only {a['p1_only_s']:.0f} s of {a['p1_allowance_s']:.0f} s allowance", file=out)


def _admin(settings: object, cmd: str, out: TextIO, err: TextIO, succeeded: Callable[[dict], bool] = lambda r: True) -> int:
    """Send one fixed command to the running service. Prints the reply as JSON; exit 1 if it was refused."""
    try:
        reply = admin_socket.call(admin_socket_path(settings), cmd)  # type: ignore[arg-type]
    except admin_socket.AdminUnavailable as exc:
        print(f"error: {exc}", file=err)
        return 1
    if not reply.get("ok"):
        print(f"error: {reply.get('error')}" + (f": {reply['message']}" if reply.get("message") else ""), file=err)
        return 1
    json.dump({k: v for k, v in reply.items() if k != "ok"}, out, indent=2)
    out.write("\n")
    return 0 if succeeded(reply) else 1


def _alerts_status(args: argparse.Namespace, settings: object, store: Store, out: TextIO) -> int:
    rep = alerts_status(store.conn, alert_config(settings), RealClock().wall())  # type: ignore[arg-type]
    if args.json:
        json.dump(rep, out, indent=2)
        out.write("\n")
        return 0
    print(f"alerts: {rep['state']} (sender {rep['sender']}, to {', '.join(rep['to']) or '-'})", file=out)
    for r in rep["alerts"]:
        extra = f" last_error={r['last_error']}" if r["last_error"] else ""
        cov = f" (covered by {r['covered_by']}%)" if r["covered_by"] else ""
        print(f"{r['month']} {r['stage']:>3}%  {r['state']:<8} attempts={r['attempts']}{extra}{cov}", file=out)
    return 0


def _budget(args: argparse.Namespace, settings: object, store: Store, out: TextIO, err: TextIO) -> int:
    budget = Budget(store, RealClock(), BudgetConfig.from_settings(settings))
    if args.action == "show":
        snap = budget.snapshot()
        if args.json:
            json.dump(snap.as_dict(), out, indent=2)
            out.write("\n")
        else:
            state = "CAPPED" if snap.capped else "P1 cutoff" if snap.p1_blocked else "warn" if snap.stage else "ok"
            print(
                f"{snap.month} (UTC): ${snap.estimate_usd:.2f} of ${snap.budget_usd:.2f} ({snap.pct:.1f}%), stage {state}",
                file=out,
            )
            print(f"awake {snap.awake_s / 3600:.2f} h over {snap.wakes} wakes ({snap.wake_failures} failed)", file=out)
        return 0
    try:
        old, new = budget.set_budget(args.usd)
    except ValueError as exc:
        raise CliError(str(exc)) from None
    print(f"budget {old:g} -> {new:g} USD for this month (audited)", file=out)
    try:  # ask the running service to re-evaluate now; without one the next admission does it from the same row
        reply = admin_socket.call(admin_socket_path(settings), "budget_reload", timeout=10)  # type: ignore[arg-type]
        print(f"service re-evaluated: stage {reply.get('stage')}, capped {reply.get('capped')}", file=out)
    except admin_socket.AdminUnavailable as exc:
        print(f"note: {exc}; the service applies the new budget at its next evaluation", file=err)
    return 0


def _date(ts: int | None) -> str:
    return "-" if ts is None else datetime.datetime.fromtimestamp(ts, datetime.UTC).strftime("%Y-%m-%d")


def _keys(args: argparse.Namespace, ks: KeyStore, out: TextIO, err: TextIO) -> None:
    if args.action == "create":
        key_id, secret = ks.create(args.name, args.tier, req_per_min=args.req_per_min, tokens_per_day=args.tokens_per_day)
        print(f"created key {args.name} (id {key_id}, tier {args.tier})", file=err)
        print("Copy the key now: it is shown once and cannot be recovered.", file=err)
        print(secret, file=out)
    elif args.action == "list":
        print(f"{'NAME':<34}{'ID':<14}{'TIER':<6}{'PREFIX':<10}{'REQ/MIN':<9}{'TOK/DAY':<9}{'CREATED':<12}REVOKED", file=out)
        for k in ks.list():
            rpm = "-" if k["req_per_min"] is None else k["req_per_min"]
            tpd = "-" if k["tokens_per_day"] is None else k["tokens_per_day"]
            print(
                f"{k['name']:<34}{k['id']:<14}{k['tier']:<6}{k['prefix']:<10}{rpm!s:<9}{tpd!s:<9}"
                f"{_date(k['created_at']):<12}{_date(k['revoked_at'])}",
                file=out,
            )
    elif args.action == "set":
        ks.set_quota(args.name, req_per_min=args.req_per_min, tokens_per_day=args.tokens_per_day)
        print(f"updated {args.name}", file=err)
    elif args.action == "revoke":
        ks.revoke(args.name)
        print(f"revoked {args.name}; the gateway refuses it within 30 s", file=err)
    elif args.action == "export":
        json.dump(ks.export(), out, indent=2)
        out.write("\n")


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    args = _parser().parse_args(argv)
    try:
        settings = load_settings(env if env is not None else os.environ)
    except ConfigError as exc:
        print(exc, file=err)
        return 2
    if args.group == "engine":
        return _admin(settings, "engine_" + args.action, out, err)
    if args.group == "alerts" and args.action == "test":
        return _admin(settings, "alerts_test", out, err, succeeded=lambda reply: bool(reply.get("sent")))
    store = Store.open(database_path(settings))
    try:
        if args.group == "alerts":
            return _alerts_status(args, settings, store, out)
        if args.group == "budget":
            return _budget(args, settings, store, out, err)
        if args.group == "usage":
            if args.day:
                try:
                    parse_day(args.day)
                except ValueError:
                    print("error: --day must be YYYY-MM-DD", file=err)
                    return 1
            _usage(args, settings, store, out)
        elif args.group == "content":
            return _content(args, store, out, err)
        else:
            ks = KeyStore(store, RealClock(), max_invited=settings.max_invited_keys)
            _keys(args, ks, out, err)
    except (KeyManagementError, CliError) as exc:
        print(f"error: {exc}", file=err)
        return 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""`lls`: operator CLI (argparse, stdlib only). Runs against the same SQLite file as the service.

Step 2 ships `lls keys create|list|set|revoke|export`, step 5 `lls usage`. Later steps add content,
budget, engine and alerts subcommands here. A new key's secret is printed once, on stdout;
it is stored only as a hash and cannot be shown again.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from typing import TextIO

from .app import database_path
from .auth import KeyManagementError, KeyStore
from .clock import RealClock
from .config import ConfigError, load_settings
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
        dest="action", required=True)
    g = content.add_parser("get", help="print one request's content by id, or a time range as JSON lines")
    g.add_argument("id", nargs="?", help="request id (decimal) or chatcmpl- id")
    g.add_argument("--since", help="ISO UTC date or datetime")
    g.add_argument("--until", help="ISO UTC date or datetime, exclusive (range at most 31 days)")
    d = content.add_parser("purge", help="delete content by id or older than a time")
    d.add_argument("id", nargs="?", help="request id (decimal) or chatcmpl- id")
    d.add_argument("--before", help="ISO UTC date or datetime")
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
    store.conn.execute("INSERT INTO audit (ts, actor, action, detail) VALUES (?, 'cli', ?, ?)",
                       (int(clock.wall()), action, detail))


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
    store = Store.open(database_path(settings))
    try:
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

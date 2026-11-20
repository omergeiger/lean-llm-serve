"""`lls`: operator CLI (argparse, stdlib only). Runs against the same SQLite file as the service.

Step 2 ships `lls keys create|list|set|revoke|export`. Later steps add content, usage,
budget, engine and alerts subcommands here. A new key's secret is printed once, on stdout;
it is stored only as a hash and cannot be shown again.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from collections.abc import Mapping, Sequence
from typing import TextIO

from .app import database_path
from .auth import KeyManagementError, KeyStore
from .clock import RealClock
from .config import ConfigError, load_settings
from .store import Store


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
    return p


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
        ks = KeyStore(store, RealClock(), max_invited=settings.max_invited_keys)
        _keys(args, ks, out, err)
    except KeyManagementError as exc:
        print(f"error: {exc}", file=err)
        return 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""SQLite store: one file, WAL, secure_delete, 0600, forward-only migrations by user_version.

The gateway process and the `lls` CLI open the same file; WAL plus a busy timeout lets
them coexist. Migrations are inline SQL (no packaged data files, nothing to forget to ship).
Add a migration by appending to MIGRATIONS; never edit an earlier one.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

MIGRATIONS: tuple[str, ...] = (
    # 1: keys (ADR-0003), per-day usage counters (FR-21), operator audit log (design 4)
    """
    CREATE TABLE keys (
        id             TEXT PRIMARY KEY,
        name           TEXT NOT NULL UNIQUE,
        tier           TEXT NOT NULL CHECK (tier IN ('P0', 'P1')),
        key_hash       TEXT NOT NULL UNIQUE,
        prefix         TEXT NOT NULL,
        req_per_min    INTEGER,
        tokens_per_day INTEGER,
        created_at     INTEGER NOT NULL,
        revoked_at     INTEGER
    );
    CREATE TABLE usage_daily (
        key_id   TEXT NOT NULL,
        day      TEXT NOT NULL,
        requests INTEGER NOT NULL DEFAULT 0,
        tokens   INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (key_id, day)
    );
    CREATE TABLE audit (
        id     INTEGER PRIMARY KEY AUTOINCREMENT,
        ts     INTEGER NOT NULL,
        actor  TEXT NOT NULL,
        action TEXT NOT NULL,
        detail TEXT NOT NULL
    );
    """,
    # 2: wake audit log (also the only source for wake-limit enforcement, AD-7), P1-only awake time
    # per day (design 7.3), GPU-seconds per key (AD-14)
    """
    CREATE TABLE wakes (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at  INTEGER NOT NULL,
        cause       TEXT NOT NULL CHECK (cause IN ('request', 'cli')),
        key_id      TEXT,
        tier        TEXT NOT NULL CHECK (tier IN ('P0', 'P1')),
        pod_id      TEXT,
        gpu_type    TEXT,
        rate_usd_h  REAL,
        ready_at    INTEGER,
        ended_at    INTEGER,
        end_reason  TEXT
    );
    CREATE INDEX wakes_key_day ON wakes (key_id, started_at);
    CREATE TABLE awake_daily (
        day       TEXT PRIMARY KEY,
        p0_s      REAL NOT NULL DEFAULT 0,
        p1_only_s REAL NOT NULL DEFAULT 0
    );
    ALTER TABLE usage_daily ADD COLUMN gpu_s REAL NOT NULL DEFAULT 0;
    """,
    # 3: request metadata, all tiers (FR-23). Ids, counts and timings only: never prompt, output,
    # session_id or user text (P1 content is never stored, SM-7).
    """
    CREATE TABLE requests (
        id                INTEGER PRIMARY KEY AUTOINCREMENT,
        ts                INTEGER NOT NULL,
        key_id            TEXT NOT NULL,
        tier              TEXT NOT NULL CHECK (tier IN ('P0', 'P1')),
        status            TEXT NOT NULL CHECK (status IN ('ok', 'error', 'client_gone')),
        error_code        TEXT,
        stream            INTEGER NOT NULL DEFAULT 0,
        prompt_tokens     INTEGER NOT NULL DEFAULT 0,
        completion_tokens INTEGER NOT NULL DEFAULT 0,
        queue_wait_ms     INTEGER NOT NULL DEFAULT 0,
        duration_ms       INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX requests_ts ON requests (ts);
    """,
    # 4: P0 request content (FR-24). Only P0 rows can exist: the write path refuses P1 (SM-7). The sweeper
    # (store/retention.py) is the only deleter; `lls content purge` is the operator's early delete.
    """
    CREATE TABLE content (
        request_id  INTEGER PRIMARY KEY,
        ts          INTEGER NOT NULL,
        key_id      TEXT NOT NULL,
        response_id TEXT NOT NULL UNIQUE,
        messages    TEXT NOT NULL,
        completion  TEXT NOT NULL
    );
    CREATE INDEX content_ts ON content (ts);
    """,
    # 5: cost meter (ADR-0004), one row per UTC month. Awake seconds and the rate are NOT stored: they are
    # derived from `wakes` (single source of truth). `budget_usd` is the month's cap (env default, or set by
    # `lls budget set`); `stage` is the highest stage reached (never lowered inside the month: the step 9 alert
    # record point); `cap_state` is 'capped' while the cap stage holds.
    """
    CREATE TABLE meter (
        month      TEXT PRIMARY KEY,
        budget_usd REAL NOT NULL,
        stage      INTEGER NOT NULL DEFAULT 0,
        cap_state  TEXT NOT NULL DEFAULT '' CHECK (cap_state IN ('', 'capped'))
    );
    """,
    # 6: budget alert records (FR-34, design 7.2), one row per (month, stage), inserted in the same transaction
    # that raises `meter.stage`. `covered_by` is set on a lower stage crossed in the same jump as a higher one
    # (that stage's email covers it); only error class names go in `last_error`.
    """
    CREATE TABLE alerts (
        month        TEXT NOT NULL,
        stage        INTEGER NOT NULL,
        crossed_at   INTEGER NOT NULL,
        estimate_usd REAL NOT NULL,
        budget_usd   REAL NOT NULL,
        sent_at      INTEGER,
        attempts     INTEGER NOT NULL DEFAULT 0,
        last_error   TEXT NOT NULL DEFAULT '',
        covered_by   INTEGER,
        PRIMARY KEY (month, stage)
    );
    """,
)


class Store:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @classmethod
    def open(cls, path: str | os.PathLike[str]) -> Store:
        """Open (creating if needed) the database. Use ':memory:' for tests."""
        target = str(path)
        if target != ":memory:":
            p = Path(target)
            p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if not p.exists():
                os.close(os.open(p, os.O_CREAT | os.O_WRONLY, 0o600))
            else:
                p.chmod(0o600)
        conn = sqlite3.connect(target, isolation_level=None, check_same_thread=False, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        if target != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL")
        store = cls(conn)
        store._migrate()
        return store

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError(f"database schema {version} is newer than this program ({len(MIGRATIONS)})")
        for i in range(version, len(MIGRATIONS)):
            self.conn.executescript("BEGIN;" + MIGRATIONS[i] + f"PRAGMA user_version = {i + 1};COMMIT;")

    def close(self) -> None:
        self.conn.close()

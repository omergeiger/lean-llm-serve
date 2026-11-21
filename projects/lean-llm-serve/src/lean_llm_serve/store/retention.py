"""Retention sweeper (FR-24, FR-25, AD-34): the only automatic deleter.

Per-table rules (design 4, build plan 7.4). Cutoffs come from the injected clock's wall time. Counts only in
logs, never rows. `meter` and `alerts` are not touched here.
"""

from __future__ import annotations

import datetime
import logging
import sqlite3
from collections.abc import Mapping

from ..clock import Clock

log = logging.getLogger("lean_llm_serve")
SWEEP_INTERVAL_S = 3600
FIXED_DAYS = 400  # usage_daily, awake_daily, wakes, audit


def sweep(conn: sqlite3.Connection, retention: Mapping[str, tuple[int, int]], now_wall: float) -> dict[str, int]:
    """Delete expired rows in one transaction; returns rows deleted per table."""
    now = int(now_wall)
    fixed_ts = now - FIXED_DAYS * 86400
    fixed_day = datetime.datetime.fromtimestamp(fixed_ts, datetime.UTC).strftime("%Y-%m-%d")
    counts: dict[str, int] = {}
    conn.execute("BEGIN IMMEDIATE")
    try:
        n = 0
        for tier, (_, metadata_days) in retention.items():
            n += conn.execute("DELETE FROM requests WHERE tier = ? AND ts < ?", (tier, now - metadata_days * 86400)).rowcount
        counts["requests"] = n
        content_days = retention["P0"][0]  # 0 = keep nothing, whatever the row's age
        counts["content"] = conn.execute(
            "DELETE FROM content WHERE ts < ? OR ? = 0", (now - content_days * 86400, content_days)).rowcount
        counts["usage_daily"] = conn.execute("DELETE FROM usage_daily WHERE day < ?", (fixed_day,)).rowcount
        counts["awake_daily"] = conn.execute("DELETE FROM awake_daily WHERE day < ?", (fixed_day,)).rowcount
        counts["wakes"] = conn.execute(
            "DELETE FROM wakes WHERE started_at < ? AND ended_at IS NOT NULL", (fixed_ts,)).rowcount
        counts["audit"] = conn.execute("DELETE FROM audit WHERE ts < ?", (fixed_ts,)).rowcount
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    if counts["content"]:
        checkpoint(conn)
    return counts


def checkpoint(conn: sqlite3.Connection) -> None:
    """Best effort: truncate the WAL so purged text does not linger there. A busy checkpoint is not an error."""
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    except sqlite3.Error:
        log.warning("wal_checkpoint_failed")


async def sweep_loop(conn: sqlite3.Connection, retention: Mapping[str, tuple[int, int]], clock: Clock) -> None:
    """Once at startup, then every SWEEP_INTERVAL_S. A failed run is logged (no detail) and the loop goes on."""
    while True:
        try:
            counts = sweep(conn, retention, clock.wall())
            log.info("retention_sweep " + " ".join(f"{k}={v}" for k, v in counts.items()))
        except Exception:
            log.warning("retention_sweep_failed")
        await clock.sleep(SWEEP_INTERVAL_S)

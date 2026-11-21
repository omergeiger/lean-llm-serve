"""Wake ledger: `wakes` audit rows, awake-time accounting and GPU-seconds (design 7.3, AD-7, AD-14).

- Wake limits are counted from the `wakes` table only (one row per wake episode, inserted when the
  wake starts, so failed and cancelled wakes count and joiners never do).
- `awake_daily` splits each awake second into P0 or P1-only; the P1 allowance reads `p1_only_s`.
- `usage_daily.gpu_s` is the per-key GPU allocation: generation time plus the create-to-ready
  time of the wakes the key triggered.
Day = UTC day of the injected clock's wall time.
"""

from __future__ import annotations

import datetime

from .clock import Clock
from .limits import seconds_to_utc_midnight, utc_day
from .store import Store

REQUESTS_KEEP_DAYS = 30  # retention of the `requests` metadata table
REQUESTS_MAX_PER_KEY_DAY = 20000  # recorded rows per key per UTC day (bounds table growth from a spamming valid key)


def parse_day(day: str) -> str:
    """Strict YYYY-MM-DD (ASCII, zero padded, real date) or ValueError. Returns the canonical string."""
    if len(day) == 10 and day.isascii() and datetime.date.fromisoformat(day).isoformat() == day:
        return day
    raise ValueError("day must be YYYY-MM-DD")


class WakeLedger:
    def __init__(self, store: Store, clock: Clock) -> None:
        self.db, self.clock = store.conn, clock
        self._rows: dict[tuple[str, str], int] = {}  # (key_id, day) -> rows recorded since start
        self._pruned_day = ""

    def _day(self) -> str:
        return utc_day(self.clock.wall())

    def retry_after_s(self) -> int:
        return seconds_to_utc_midnight(self.clock.wall())

    # -- wakes -------------------------------------------------------------------------

    def start(self, cause: str, key_id: str | None, tier: str) -> int:
        cur = self.db.execute(
            "INSERT INTO wakes (started_at, cause, key_id, tier) VALUES (?, ?, ?, ?)",
            (int(self.clock.wall()), cause, key_id, tier),
        )
        return int(cur.lastrowid or 0)

    def set_pod(self, wake_id: int, pod_id: str, rate_usd_h: float | None) -> None:
        self.db.execute("UPDATE wakes SET pod_id = ?, rate_usd_h = ? WHERE id = ?", (pod_id, rate_usd_h, wake_id))

    def ready(self, wake_id: int) -> None:
        self.db.execute("UPDATE wakes SET ready_at = ? WHERE id = ?", (int(self.clock.wall()), wake_id))

    def end(self, wake_id: int, reason: str) -> None:
        """First reason wins (a failed wake is not re-labelled)."""
        self.db.execute(
            "UPDATE wakes SET ended_at = ?, end_reason = ? WHERE id = ? AND ended_at IS NULL",
            (int(self.clock.wall()), reason, wake_id),
        )

    def wakes_today(self, key_id: str) -> int:
        """P1 wakes this UTC day triggered by `key_id` (the only enforcement source, AD-7)."""
        start = int(self.clock.wall()) // 86400 * 86400
        row = self.db.execute(
            "SELECT COUNT(*) FROM wakes WHERE key_id = ? AND tier = 'P1' AND started_at >= ? AND started_at < ?",
            (key_id, start, start + 86400),
        ).fetchone()
        return int(row[0])

    # -- awake time --------------------------------------------------------------------

    def add_awake(self, seconds: float, p0: bool) -> None:
        if seconds <= 0:
            return
        col = "p0_s" if p0 else "p1_only_s"
        self.db.execute(
            f"INSERT INTO awake_daily (day, {col}) VALUES (?, ?)"
            f" ON CONFLICT (day) DO UPDATE SET {col} = {col} + excluded.{col}",
            (self._day(), seconds),
        )

    def p1_only_s_today(self) -> float:
        row = self.db.execute("SELECT p1_only_s FROM awake_daily WHERE day = ?", (self._day(),)).fetchone()
        return float(row[0]) if row else 0.0

    # -- GPU seconds -------------------------------------------------------------------

    def add_gpu_s(self, key_id: str, seconds: float) -> None:
        if seconds <= 0:
            return
        self.db.execute(
            "INSERT INTO usage_daily (key_id, day, requests, tokens, gpu_s) VALUES (?, ?, 0, 0, ?)"
            " ON CONFLICT (key_id, day) DO UPDATE SET gpu_s = gpu_s + excluded.gpu_s",
            (key_id, self._day(), seconds),
        )

    def gpu_s_today(self, key_id: str) -> float:
        row = self.db.execute("SELECT gpu_s FROM usage_daily WHERE key_id = ? AND day = ?", (key_id, self._day())).fetchone()
        return float(row[0]) if row else 0.0

    # -- request metadata and report -----------------------------------------------------

    def record_request(self, key_id: str, tier: str, status: str, *, error_code: str | None = None,
                       stream: bool = False, prompt_tokens: int = 0, completion_tokens: int = 0,
                       queue_wait_ms: int = 0, duration_ms: int = 0) -> None:
        """One metadata row per request of any tier (FR-23). Never content. Bounded: per-key daily row cap,
        30-day retention (pruned once per UTC day)."""
        day = self._day()
        n = self._rows.get((key_id, day), 0)
        if n >= REQUESTS_MAX_PER_KEY_DAY:
            return
        if self._pruned_day != day:
            self._pruned_day = day
            self._rows = {}
            self.db.execute("DELETE FROM requests WHERE ts < ?", (int(self.clock.wall()) - REQUESTS_KEEP_DAYS * 86400,))
        self._rows[(key_id, day)] = n + 1
        self.db.execute(
            "INSERT INTO requests (ts, key_id, tier, status, error_code, stream, prompt_tokens, completion_tokens,"
            " queue_wait_ms, duration_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (int(self.clock.wall()), key_id, tier, status, error_code, int(stream), prompt_tokens, completion_tokens,
             queue_wait_ms, duration_ms),
        )

    def report(self, day: str | None = None, p1_allowance_s: float | None = None) -> dict:
        """Usage for one UTC day: per-key figures, awake split and wake counts (all read from the tables)."""
        day = parse_day(day) if day else self._day()
        t0 = int(datetime.datetime.fromisoformat(day).replace(tzinfo=datetime.UTC).timestamp())  # UTC midnight
        keys = self.db.execute(
            "SELECT u.key_id, COALESCE(k.name, u.key_id) AS name, COALESCE(k.tier, '?') AS tier,"
            " u.requests, u.tokens, u.gpu_s,"
            " (SELECT COUNT(*) FROM wakes w WHERE w.key_id = u.key_id AND w.started_at >= ? AND w.started_at < ?) AS wakes"
            " FROM usage_daily u LEFT JOIN keys k ON k.id = u.key_id WHERE u.day = ? ORDER BY u.gpu_s DESC, name",
            (t0, t0 + 86400, day),
        ).fetchall()
        awake = self.db.execute("SELECT p0_s, p1_only_s FROM awake_daily WHERE day = ?", (day,)).fetchone()
        p0_s, p1_s = (float(awake[0]), float(awake[1])) if awake else (0.0, 0.0)
        out: dict = {
            "day": day,
            "keys": [dict(r) for r in keys],
            "awake": {"p0_s": round(p0_s, 1), "p1_only_s": round(p1_s, 1)},
        }
        if p1_allowance_s is not None:
            out["awake"]["p1_allowance_s"] = p1_allowance_s
        return out

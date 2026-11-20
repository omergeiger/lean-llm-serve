"""Wake ledger: `wakes` audit rows, awake-time accounting and GPU-seconds (design 7.3, AD-7, AD-14).

- Wake limits are counted from the `wakes` table only (one row per wake episode, inserted when the
  wake starts, so failed and cancelled wakes count and joiners never do).
- `awake_daily` splits each awake second into P0 or P1-only; the P1 allowance reads `p1_only_s`.
- `usage_daily.gpu_s` is the per-key GPU allocation: generation time plus the create-to-ready
  time of the wakes the key triggered.
Day = UTC day of the injected clock's wall time.
"""

from __future__ import annotations

from .clock import Clock
from .limits import seconds_to_utc_midnight, utc_day
from .store import Store


class WakeLedger:
    def __init__(self, store: Store, clock: Clock) -> None:
        self.db, self.clock = store.conn, clock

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

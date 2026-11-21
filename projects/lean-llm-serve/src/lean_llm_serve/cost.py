"""Cost meter and budget stages (ADR-0004 layer 2, design 7.1, FR-22, NFR-8).

    estimate = COST_FIXED_MONTHLY_USD + sum over the month's wakes of awake_hours * rate

Awake time is create-to-confirmed-terminate from the `wakes` rows (an open row counts up to now), clipped to
the UTC month. The rate is `wakes.rate_usd_h` (the pod's reported cost). A row without a usable rate (none, or 0: an aborted pod
or a wake still starting, S18) is charged at ENGINE_MAX_USD_H: unknown means the conservative upper bound.

One stage function, `Budget.evaluate`, is the only writer of stage state. It runs on admission, on every wake
path, every 60 s while awake (`budget_loop`), at sleep and after `lls budget set` (via the admin socket).
Stages: 0, warn (70), P1 cutoff (85), cap (100); the percentages come from config.

At the cap (GQ-9 A): `refusal` returns `budget_cap_reached` for every tier with retry-after at the start of
next UTC month, `cap_state` is persisted, and `on_cap` is called on every evaluation while capped so the host
controller drains and terminates the pod (S17). The gateway itself stays up. No wake override exists.

Alerts (step 9): the `alerts` rows are inserted in the same transaction that raises `meter.stage`, then `on_stage`
is called once per stage newly reached in a month (it only wakes the sender; it never blocks).
Raising the budget never lowers `meter.stage`, so a stage never repeats inside a month.
"""

from __future__ import annotations

import calendar
import contextlib
import logging
import math
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from .clock import Clock
from .errors import ApiError
from .store import Store

log = logging.getLogger("lean_llm_serve.cost")

BUDGET_TICK_S = 60
BUDGET_MAX_USD = 100_000.0  # sanity bound for `lls budget set`


@dataclass(frozen=True)
class BudgetConfig:
    budget_usd: float = 20.0  # default for a month with no `budget set`
    fixed_usd: float = 1.75
    warn_pct: int = 70
    cutoff_pct: int = 85
    cap_pct: int = 100
    max_usd_h: float = 0.59

    @classmethod
    def from_settings(cls, s: Any) -> BudgetConfig:
        return cls(
            s.budget_monthly_usd,
            s.cost_fixed_monthly_usd,
            s.budget_warn_pct,
            s.budget_p1_cutoff_pct,
            s.budget_cap_pct,
            s.engine_max_usd_h,
        )


@dataclass(frozen=True)
class Snapshot:
    month: str
    estimate_usd: float
    budget_usd: float
    pct: float
    stage: int  # 0, or the warn / cutoff / cap percentage reached
    capped: bool
    p1_blocked: bool
    awake_s: int
    wakes: int
    wake_failures: int

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["estimate_usd"], d["pct"] = round(self.estimate_usd, 4), round(self.pct, 1)
        return d


@dataclass(frozen=True)
class StageCrossing:
    month: str
    stage: int
    estimate_usd: float
    budget_usd: float


def month_bounds(wall: float) -> tuple[str, int, int]:
    """(YYYY-MM, start, end) of the UTC month containing `wall`; `end` is the first second of the next month."""
    t = time.gmtime(wall)
    start = calendar.timegm((t.tm_year, t.tm_mon, 1, 0, 0, 0))
    ny, nm = (t.tm_year + 1, 1) if t.tm_mon == 12 else (t.tm_year, t.tm_mon + 1)
    return f"{t.tm_year:04d}-{t.tm_mon:02d}", start, calendar.timegm((ny, nm, 1, 0, 0, 0))


class Budget:
    def __init__(self, store: Store, clock: Clock, config: BudgetConfig) -> None:
        self.db, self.clock, self.cfg = store.conn, clock, config
        self.on_cap: Callable[[], None] | None = None
        self.on_stage: Callable[[StageCrossing], None] | None = None

    # -- read-only -----------------------------------------------------------------------

    def retry_after_s(self) -> int:
        return max(1, math.ceil(month_bounds(self.clock.wall())[2] - self.clock.wall()))

    def budget_usd(self, month: str) -> float:
        row = self.db.execute("SELECT budget_usd FROM meter WHERE month = ?", (month,)).fetchone()
        return float(row[0]) if row else self.cfg.budget_usd

    def snapshot(self) -> Snapshot:
        wall = self.clock.wall()
        month, m0, m1 = month_bounds(wall)
        now = int(wall)
        secs, usd = self.db.execute(
            "SELECT COALESCE(SUM(s), 0), COALESCE(SUM(s * COALESCE(NULLIF(rate_usd_h, 0), ?)), 0) / 3600.0 FROM ("
            " SELECT rate_usd_h, MAX(0, MIN(COALESCE(ended_at, ?), ?) - MAX(started_at, ?)) AS s FROM wakes"
            " WHERE started_at < ? AND COALESCE(ended_at, ?) > ?)",
            (self.cfg.max_usd_h, now, m1, m0, m1, now, m0),
        ).fetchone()
        wakes, failed = self.db.execute(
            "SELECT COUNT(*), COALESCE(SUM(end_reason = 'failed'), 0) FROM wakes WHERE started_at >= ? AND started_at < ?",
            (m0, m1),
        ).fetchone()
        est = self.cfg.fixed_usd + float(usd)
        budget = self.budget_usd(month)
        cfg = self.cfg
        stage = 0
        for pct in (cfg.warn_pct, cfg.cutoff_pct, cfg.cap_pct):
            if est >= budget * pct / 100:  # budget 0 makes every stage true: fail closed
                stage = pct
        return Snapshot(
            month,
            est,
            budget,
            est / budget * 100 if budget > 0 else math.inf,
            stage,
            stage >= cfg.cap_pct,
            stage >= cfg.cutoff_pct,
            int(secs),
            int(wakes),
            int(failed),
        )

    # -- the stage function --------------------------------------------------------------

    def evaluate(self) -> Snapshot:
        """Recompute the stage, persist `stage` and `cap_state`, fire hooks. Never raises from a hook."""
        snap = self.snapshot()
        self.db.execute("INSERT OR IGNORE INTO meter (month, budget_usd) VALUES (?, ?)", (snap.month, snap.budget_usd))
        row = self.db.execute("SELECT stage, cap_state FROM meter WHERE month = ?", (snap.month,)).fetchone()
        cap_state = "capped" if snap.capped else ""
        if row["cap_state"] != cap_state:
            self.db.execute("UPDATE meter SET cap_state = ? WHERE month = ?", (cap_state, snap.month))
        if snap.stage > row["stage"]:
            try:
                self._record_stage(snap, row["stage"])
            except Exception as exc:  # S25: the alert record must never stop the cap or the pod termination below
                log.error("stage_record_failed stage=%s error=%s", snap.stage, type(exc).__name__)  # retried next evaluation
            else:
                self._call(self.on_stage, StageCrossing(snap.month, snap.stage, snap.estimate_usd, snap.budget_usd))
        if snap.capped:
            self._call(self.on_cap)
        return snap

    def _record_stage(self, snap: Snapshot, old_stage: int) -> None:
        """Raise `meter.stage` and insert the alert rows in ONE transaction (T36): no crash window between them.

        Every configured stage in (old, new] gets a row; the highest is the one to email, lower ones are
        `covered_by` it. INSERT OR IGNORE on (month, stage): a stage never repeats inside a month.
        """
        cfg = self.cfg
        crossed = [p for p in (cfg.warn_pct, cfg.cutoff_pct, cfg.cap_pct) if old_stage < p <= snap.stage]
        now = int(self.clock.wall())
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("UPDATE meter SET stage = ? WHERE month = ?", (snap.stage, snap.month))
            for p in crossed:
                self.db.execute(
                    "INSERT OR IGNORE INTO alerts (month, stage, crossed_at, estimate_usd, budget_usd, covered_by)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (snap.month, p, now, snap.estimate_usd, snap.budget_usd, snap.stage if p < snap.stage else None),
                )
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    @staticmethod
    def _call(hook: Callable[..., None] | None, *args: Any) -> None:
        if hook is not None:
            try:
                hook(*args)
            except Exception:
                log.warning("budget_hook_failed")

    def refusal(self, tier: str) -> ApiError | None:
        """The error a new generation request of `tier` gets right now, or None (design 7.1)."""
        snap = self.evaluate()
        if snap.capped:
            return ApiError(
                "budget_cap_reached",
                "the monthly GPU budget is used up; resets on the 1st (UTC)",
                retry_after_s=self.retry_after_s(),
            )
        if tier == "P1" and snap.p1_blocked:
            return ApiError(
                "budget_cap_reached",
                "the monthly GPU budget has reached the invited-user cutoff; resets on the 1st (UTC)",
                retry_after_s=self.retry_after_s(),
            )
        return None

    def set_budget(self, usd: float, actor: str = "cli") -> tuple[float, float]:
        """`lls budget set`: this month's budget, with an audit row. Next month starts from the env default."""
        if not (isinstance(usd, float | int) and math.isfinite(usd) and 0 < usd <= BUDGET_MAX_USD):
            raise ValueError(f"budget must be a number above 0 and at most {BUDGET_MAX_USD:g}")
        month = month_bounds(self.clock.wall())[0]
        old = self.budget_usd(month)
        self.db.execute(
            "INSERT INTO meter (month, budget_usd) VALUES (?, ?)"
            " ON CONFLICT (month) DO UPDATE SET budget_usd = excluded.budget_usd",
            (month, float(usd)),
        )
        self.db.execute(
            "INSERT INTO audit (ts, actor, action, detail) VALUES (?, ?, 'budget_set', ?)",
            (int(self.clock.wall()), actor, f"month={month} old={old:g} new={float(usd):g}"),
        )
        return old, float(usd)


async def budget_loop(budget: Budget, host: Any, clock: Clock, every: float = BUDGET_TICK_S) -> None:
    """Every 60 s while the host is not asleep (admission, sleep and `budget set` evaluate too)."""
    while True:
        await clock.sleep(every)
        if host.state != "asleep":
            with contextlib.suppress(Exception):
                budget.evaluate()

"""Cost meter, stage function and budget set (FR-22, NFR-8, S17, S18, T31) with a fake clock and no host."""

import calendar
import math

import pytest

from conftest import run
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.cost import Budget, BudgetConfig
from lean_llm_serve.store import Store
from lean_llm_serve.wakes import WakeLedger

NOV30_23H = calendar.timegm((2026, 11, 30, 23, 0, 0))
H = 3600


def rig(budget=10.0, fixed=0.0, wall=NOV30_23H, max_rate=0.59):
    clock = FakeClock(wall_start=wall)
    store = Store.open(":memory:")
    cfg = BudgetConfig(budget_usd=budget, fixed_usd=fixed, max_usd_h=max_rate)
    return clock, store, WakeLedger(store, clock), Budget(store, clock, cfg)


def wake(ledger, rate, pod="p"):
    wid = ledger.start("cli", None, "P0")
    ledger.set_pod(wid, pod, rate)
    return wid


def test_estimate_is_fixed_plus_awake_hours_times_the_row_rate_open_row_counts_to_now():
    async def go():
        clock, _, ledger, b = rig(fixed=1.75, wall=calendar.timegm((2026, 11, 10, 0, 0, 0)))
        w1 = wake(ledger, 0.5)
        await clock.advance(2 * H)
        ledger.end(w1, "idle")
        wake(ledger, 1.0, "q")  # still open
        await clock.advance(H // 2)
        snap = b.snapshot()
        assert math.isclose(snap.estimate_usd, 1.75 + 2 * 0.5 + 0.5 * 1.0)
        assert snap.awake_s == 2 * H + H // 2 and snap.wakes == 2

    run(go())


def test_unknown_rate_fails_closed_at_the_configured_maximum():
    async def go():
        clock, _, ledger, b = rig(max_rate=0.59, wall=calendar.timegm((2026, 11, 10, 0, 0, 0)))
        wake(ledger, None)  # aborted pod or wake still starting: no rate recorded
        await clock.advance(H)
        assert math.isclose(b.snapshot().estimate_usd, 0.59)

    run(go())


def test_stage_thresholds_70_85_100_and_hook_fires_once_per_stage():
    async def go():
        clock, store, ledger, b = rig(budget=10.0, wall=calendar.timegm((2026, 11, 10, 0, 0, 0)))
        crossed, capped = [], []
        b.on_stage = crossed.append
        b.on_cap = lambda: capped.append(1)
        wake(ledger, 1.0)  # $1 per hour of a $10 budget: 10 pct per hour
        for hours, stage in ((6, 0), (7, 70), (8, 70), (9, 85), (10, 100)):
            await clock.advance(H if hours > 6 else 6 * H)
            assert b.evaluate().stage == stage, hours
        assert [c.stage for c in crossed] == [70, 85, 100]
        assert crossed[0].month == "2026-11" and capped == [1]
        b.evaluate()
        assert [c.stage for c in crossed] == [70, 85, 100] and len(capped) == 2  # stages once, cap re-checked each time
        row = store.conn.execute("SELECT stage, cap_state FROM meter").fetchone()
        assert (row["stage"], row["cap_state"]) == (100, "capped")

    run(go())


def test_refusal_p1_at_cutoff_everyone_at_cap_with_retry_after_next_month():
    async def go():
        clock, _, ledger, b = rig(budget=10.0, wall=calendar.timegm((2026, 11, 29, 0, 0, 0)))
        wake(ledger, 1.0)
        await clock.advance(int(8.6 * H))
        assert b.refusal("P0") is None
        e = b.refusal("P1")
        assert e.code == "budget_cap_reached" and e.retry_after_s == calendar.timegm((2026, 12, 1, 0, 0, 0)) - int(clock.wall())
        await clock.advance(int(1.5 * H))
        for tier in ("P0", "P1"):
            assert b.refusal(tier).code == "budget_cap_reached"

    run(go())


def test_budget_set_raises_the_cap_clears_cap_state_audits_and_never_rearms_a_stage():
    async def go():
        clock, store, ledger, b = rig(budget=10.0, wall=calendar.timegm((2026, 11, 10, 0, 0, 0)))
        crossed = []
        b.on_stage = crossed.append
        wake(ledger, 1.0)
        await clock.advance(11 * H)
        assert b.evaluate().capped
        assert b.set_budget(40.0) == (10.0, 40.0)
        snap = b.evaluate()
        assert not snap.capped and snap.stage == 0 and b.refusal("P1") is None
        assert store.conn.execute("SELECT cap_state FROM meter").fetchone()[0] == ""
        assert [c.stage for c in crossed] == [100]  # a jump crosses once, at the highest stage (step 9 covers the rest)
        b.set_budget(10.0)  # lowering it again crosses nothing new inside the month
        b.evaluate()
        assert [c.stage for c in crossed] == [100]
        audit = store.conn.execute("SELECT actor, action, detail FROM audit ORDER BY id").fetchall()
        assert [(a["actor"], a["action"]) for a in audit] == [("cli", "budget_set")] * 2
        assert audit[0]["detail"] == "month=2026-11 old=10 new=40"

    run(go())


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), 1e9])
def test_budget_set_rejects_bad_values(bad):
    _, store, _, b = rig()
    with pytest.raises(ValueError):
        b.set_budget(bad)
    assert store.conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0] == 0


def test_month_boundary_splits_a_running_wake_and_resets_stage_cap_and_budget_override():
    async def go():
        clock, store, ledger, b = rig(budget=10.0, fixed=0.5)  # Nov 30 23:00 UTC
        b.set_budget(2.0)
        wake(ledger, 1.0)
        await clock.advance(H - 1)  # 23:59:59, still November
        nov = b.evaluate()
        assert nov.month == "2026-11" and nov.budget_usd == 2.0 and nov.stage == 70  # $1.50 of $2
        await clock.advance(1 + H)  # Dec 1 01:00
        dec = b.evaluate()
        assert dec.month == "2026-12" and dec.budget_usd == 10.0 and not dec.capped and dec.stage == 0
        assert math.isclose(dec.estimate_usd, 0.5 + 1.0)  # fixed again, plus only December's hour
        rows = store.conn.execute("SELECT month, budget_usd, stage FROM meter ORDER BY month").fetchall()
        assert [(r["month"], r["budget_usd"], r["stage"]) for r in rows] == [("2026-11", 2.0, 70), ("2026-12", 10.0, 0)]

    run(go())


def test_a_capped_month_does_not_carry_into_the_next_month():
    async def go():
        clock, store, ledger, b = rig(budget=0.5, fixed=0.0)
        wid = wake(ledger, 1.0)
        await clock.advance(H // 2)
        assert b.evaluate().capped and b.refusal("P0") is not None
        await clock.advance(H // 2 + 60)  # Dec 1 00:01, pod still up
        snap = b.evaluate()
        assert snap.month == "2026-12" and snap.stage == 0 and b.refusal("P0") is None
        assert [r[0] for r in store.conn.execute("SELECT cap_state FROM meter ORDER BY month")] == ["capped", ""]
        ledger.end(wid, "idle")
        assert math.isclose(b.snapshot().estimate_usd, 60 / H)

    run(go())


def test_ended_wake_in_an_earlier_month_is_not_charged_this_month():
    async def go():
        clock, _, ledger, b = rig(budget=10.0, fixed=0.0, wall=calendar.timegm((2026, 10, 31, 22, 0, 0)))
        wid = wake(ledger, 1.0)
        await clock.advance(H)
        ledger.end(wid, "idle")
        await clock.advance(3 * H)  # Nov 1 02:00
        assert b.snapshot().estimate_usd == 0.0

    run(go())


def test_close_stale_ends_open_rows_of_a_dead_process_but_keeps_their_charge():
    async def go():
        clock, _, ledger, b = rig(budget=10.0, wall=calendar.timegm((2026, 11, 10, 0, 0, 0)))
        wake(ledger, 1.0)
        await clock.advance(H)
        assert ledger.close_stale() == 1
        await clock.advance(5 * H)
        assert math.isclose(b.snapshot().estimate_usd, 1.0)  # no longer counting up

    run(go())

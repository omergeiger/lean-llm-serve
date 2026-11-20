# ADR-0004: Cost meter and behavior at the cap

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | full | cost-control mechanism, behavior at cap | 2026-11-20 | pending |

## Context
- Hard monthly cap, warn threshold, behavior-at-cap proposed by the architect; idle hosting counts; invited users cut off no later than admin (OQ-5; PRD v2 FR-22, section 9).
- On a GPU VM, spend is driven by awake time, not tokens. Dollar values are in ADR-0001 because they depend on the hosting choice.
- No cloud credentials may sit on the host for this (lean, no billing-API dependency).

## PRD Requirements Served
FR-20, FR-22, FR-23, NFR-7, NFR-8 (PRD v2)

## Reference Use Cases Affected
- All three: neutral below 85% of the cap; hurt at 100% (refused until next month or until the admin raises the cap).

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: In-service awake-time meter, staged limits, stop host at cap | code only | $0 / $0 | low: set hourly rate once | low | 12 |
| B: Poll the provider billing API | +SDK, +credentials on host | $0 / about $0 | med: hours of billing lag | high | 7 |
| C: Provider budget alert only | none in service | $0 / $0 | low | med | 10 (fails FR-22) |

- **A:** `estimate = COST_FIXED_MONTHLY_USD + awake_hours * COST_HOURLY_USD + boots * boot_overhead`. Process uptime is persisted every minute. Stages: warn 70% (status in `/readyz` and usage report), P1 cutoff 85% (`budget_cap_reached`), cap 100% (all generation refused, then the idle action stops the host). Per-key cost is allocated by generation time.
- **B:** exact numbers, but billing data lags by hours (overshoot), needs cloud credentials on the host and a provider SDK. L1 0, L5 1.
- **C:** a backstop, not a guard: it notifies but enforces nothing. Kept as a runbook step alongside A.

**Behavior-at-cap variants for A (choose one):**
- **A1 (recommended) hard stop:** at 100% refuse P0 and P1 and stop the host. Admin lifts it by raising `BUDGET_MONTHLY_USD` and waking the host.
- **A2 soft for admin:** at 100% P0 continues with a warning header; P1 stays refused. Never stops spend by itself, so it fails US-3.

## M2 Impact
- Usage rows carry `session_id`, so an agent loop's many calls roll up to one cost figure; a per-loop budget is a later check in the same stage function. Extension point: yes, keep the stage check as one function the scheduler calls before admission.

## Recommendation
Option A with A1, plus a provider budget alert from the runbook as a backstop. It needs no credentials or SDK, cannot lag, and is the only option that actually stops spend at the cap.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|

## Disputed - for Human Decision
(none)

## Decision

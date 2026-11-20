# ADR-0004: Cost meter, cap values and behavior at the cap

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | full | cost-control mechanism, cap, warn threshold, behavior at cap | 2026-11-20 | pending (Gate 2 early answers: A1 at cap; $0 target, else $10 hard cap) |

## Context
- Behavior at cap is decided: A1, refuse all generation (admin included) and stop the host. Target $0; otherwise $10/month covering everything.
- On a VM, spend is driven by host uptime, not tokens. On the recommended $0 host (ADR-0001 A) expected spend is $0, so the meter mainly guards against the host being moved to a billed shape.
- No cloud credentials or billing API on the host. NFR-8 (overshoot only by running requests) and NFR-10 (auto-restart) must not conflict.

## PRD Requirements Served
FR-20, FR-22, FR-23, NFR-7, NFR-8, NFR-10 (PRD v2)

## Reference Use Cases Affected
- All three: neutral below the cap; hurt at the cap (refused until next month or until the admin raises it). On option A the cap is never reached unless a billed rate is configured.

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: In-service host-uptime meter, staged limits, A1 at cap | code only | $0 / $0 | low: rates set once | low | 12 |
| B: Poll the provider billing API | +SDK, +credentials | $0 / $0 | med: billing lag | high | 7 |
| C: Provider budget alert only | none | $0 / $0 | low | med | 10 (fails FR-22) |

- **A:** `estimate = COST_FIXED_MONTHLY_USD + host_uptime_h * COST_HOURLY_USD`, host uptime from boot time, persisted each minute. Stages: warn 70% (`budget_warn` in `/readyz`, figures in P0 report), P1 cutoff 85%, cap 100%.
- **B:** exact but lagging, needs credentials and an SDK on the host. L1 0, L5 1.
- **C:** notifies, enforces nothing. Kept as a runbook backstop with A.

**Values per hosting option (details: [design.md section 7](../design.md)):**
- **ADR-0001 A ($0):** `BUDGET_MONTHLY_USD=0`, rates 0. Cap reached = any positive estimate. Real guards: Oracle account kept Free Tier only (cannot be billed; second-hand, verify at sign-up) plus a provider budget alert.
- **B or C:** cap $10, warn $7, P1 cutoff $8.50, rates set to the billed price.

**At the cap (A1):** refuse new generation for P0 and P1 (`budget_cap_reached`, retry-after = next month); let running requests finish within `REQUEST_TIMEOUT_S` (the NFR-8 allowance); persist `cap_state`; run the host-power action (sentinel -> host poweroff).
**Cap stop vs NFR-10:** a cap stop is deliberate, not a crash; restart policy covers crashes only. Booting with the cap still reached starts in capped mode (not ready, generation refused) and powers off after 15 min unless the admin runs `lls budget set <usd>` (stored in SQLite, no redeploy).
**Host ceiling (S2):** a systemd max-uptime power-off only in the stop-on-idle option C; off on always-on hosts.

## M2 Impact
- Usage rows carry `session_id`, so an agent loop rolls up to one cost; a per-loop budget is a later check in the same stage function. Extension point: yes, keep the stage check as one function the scheduler calls.

## Recommendation
Option A with A1, a $0 cap on the recommended free host ($10 on B or C), and a provider budget alert as backstop. It needs no credentials, cannot lag, and is the only option that stops spend itself.

**Question:** Approve the in-service meter with A1, a $0 cap on the free host ($10 if a paid host is chosen) and warn 70% / P1 cutoff 85%?

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S2 | security-engineer | Host max-uptime power-off; meter host uptime; idle reset by authenticated requests only | Accepted, adapted | Host uptime and auth-only idle reset adopted; ceiling only on stop-on-idle hosts, since on a $0 always-on host it removes service and saves nothing |
| S6 | security-engineer | Minimal `/readyz` | Accepted, adapted | Ready/not-ready plus one `budget_warn` boolean, which FR-22 requires; no figures |
| orch | orchestrator | Cap shutdown vs NFR-8/NFR-10 | Accepted | Drain running requests, capped boot mode with 15 min grace (above) |

## Disputed - for Human Decision
(none)

## Decision

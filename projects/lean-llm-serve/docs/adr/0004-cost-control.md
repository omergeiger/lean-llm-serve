# ADR-0004: External spend cap, in-service meter and behavior at the cap

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Accepted | full | cost-control mechanism, cap, warn threshold, behavior at cap, budget alerts, wake limits | 2026-11-20 | Gate 2 answers round 2: GQ-4 (approved), GQ-9 (option A), budget email alerts, GQ-11 (option A) |

## Context
- The cap must be enforced by the provider or billing arrangement, set in advance; the service's own meter may stay as a second layer. Up to 10% over the cap is acceptable ($22 on $20).
- Behavior at the cap: A1, refined by GQ-9 option A (gateway stays up). Email the admin at each stage (FR-34). Invited users cannot keep the GPU awake cheaply (GQ-11).
- Research shows $20 is enough for the recommended stack (ADR-0001 A: $13.90 typical at 45 awake hours; $20 buys about 67 A5000 hours). Rates and sources: [design.md sections 6, 7, 13](../design.md).

## PRD Requirements Served
FR-20, FR-21 (wake limits), FR-22, FR-23, FR-34, NFR-7, NFR-8, NFR-10 (PRD v4)

## Reference Use Cases Affected
- All three: neutral below the cap; hurt at the cap (refused until top-up or next month). At about $14 typical the cap is rarely reached.

## Options
External mechanisms, ranked by how hard they stop spend:

| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| E1: Fixed-price monthly plan | none | price = cap | none | low | 12 (only for always-on CPU, ADR-0001 D) |
| E2: Prepaid credit, auto-pay off (RunPod) | none | $0 / $0 | low: monthly top-up by hand | med | 11 |
| E3: Provider budget action stops the instance (AWS Budgets) | IAM role for Budgets, no running part | $0 / $0 | low | med | 10 |
| E3-GCP: budget -> Pub/Sub -> function stops the VM | +1 function, +1 service account | $0 / $0 (free tier, unverified) | med | high | 7 |
| E4: Budget alert, notify only | none | $0 / $0 | low | low | 12 (enforces nothing) |
| L2: In-service meter (second layer, all options) | code only | $0 / $0 | low | low | 12 |

- **E1:** cannot exceed the plan price; no stop-on-idle GPU fits $50 as a fixed plan.
- **E2:** RunPod stops all pods at $0 balance. Balance carries over, so the operator tops up to $20 on the 1st. A volume left at $0 balance may eventually be terminated (no day count documented; [providers brief](../human-briefs/providers.md)).
- **E3:** billing data refreshes at least daily; assuming 36 h lag, 36 h x $0.23 = $8.30, so trigger at $13 to stay under $22.
- **E3-GCP:** no native stop; at $0.43/h a 36 h lag is $15, so the trigger would sit near $7.
- **L2:** the gateway starts and stops the engine host, so awake time is exact: `fixed + awake_h x rate`. Warn 70%, P1 cutoff 85%, cap 100%.

**Per option:** A: E2 $20 + L2 + E4. B: E3 at $13 + L2 + E4. C: L2 + E4 (E3-GCP needs approval). D: E1. Oracle gateway account kept Free Tier only (Oracle docs: the card is not charged unless the account is upgraded).

**At the cap (A1, W4 form):** refuse all new generation (`budget_cap_reached`, retry-after = next month), let running requests finish within `REQUEST_TIMEOUT_S` (NFR-8), persist `cap_state`, terminate the GPU host. The $0 gateway stays up so callers get the FR-8 error, not a connection failure. If E2 trips first, the next wake fails and the gateway returns `budget_cap_reached`. Raise: top up, then `lls budget set <usd>`. **S2:** engine host terminated after 8 h awake.

**Budget email alerts (FR-34):** one email per stage per month (70/85/100%) via stdlib `smtplib` to an existing mailbox, from an in-process task; persisted in SQLite, retried 3 times, never on the request path ([design.md 7.2](../design.md)). **P1 wake limits (GQ-11):** 2 wakes per P1 key per day, about 2 h P1-only awake time per day, admin exempt ([design.md 7.3](../design.md)).

**Worst-case overshoot (A):** $0 over the loaded credit; Oracle $0. A gateway crash with the pod up burns at most the remaining credit.

## M2 Impact
- Usage rows carry `session_id`, so an agent loop rolls up to one cost; a per-loop budget is a later check in the same stage function. Extension point: yes, keep the stage check as one function the scheduler calls.

## Recommendation
E2 with a $20 prepaid RunPod credit (auto-pay off) as the external cap, plus the L2 meter at $20 (warn 70%, P1 cutoff 85%) and a low-balance email. It is the hardest stop available for a GPU, needs no extra component or credential, and has $0 worst-case overshoot.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S2 | security-engineer | Host max-uptime power-off; meter host uptime; idle reset by authenticated requests only | Accepted, adapted | Now enforced by the gateway on the remote engine host; awake time is exact because the gateway starts and stops it |
| S6 | security-engineer | Minimal `/readyz` | Accepted, adapted | Ready/not-ready, `engine: asleep/waking/ready` and one `budget_warn` boolean; no figures |
| orch | orchestrator | Cap shutdown vs NFR-8/NFR-10 | Accepted | Drain running requests; gateway stays up in capped mode, so no capped-boot loop is needed |
| S12 | security-engineer | Wake abuse: per-key wakes/day, global P1 awake allowance | Accepted | Approved as GQ-11 A; cost is awake time, which token quotas miss |
| S17 | security-engineer | Cap bypass: budget first in every wake path, terminate retries, audited `lls budget set`, UTC month, top up exactly $20 | Accepted, except `--force` | No wake override at the cap: to wake at the cap, raise the cap (`lls budget set`); keeps GQ-9 literal and one path fewer |
| S18 | security-engineer | Meter from create to confirmed terminate; actual rate; rate above `ENGINE_MAX_USD_H` aborts the wake | Accepted | Makes layer 2 conservative at no cost |

## Disputed - for Human Decision
(none)

## Decision
- **Chosen (GQ-4):** E2, RunPod prepaid credit with auto-pay **off**, topped up by hand on the 1st of each month to a balance of exactly **$20**, low-balance email on. Oracle account kept Free Tier only. Layer 2 meter: warn 70%, P1 cutoff 85%, cap 100%. Raising the cap mid-month: top up, then `lls budget set <usd>`.
- **At the cap (GQ-9 A):** gateway stays up; all new generation (P0 and P1) refused with `budget_cap_reached`, retry-after at the next month; running requests finish within `REQUEST_TIMEOUT_S`; `cap_state` persisted; GPU pod terminated.
- **Budget email alerts (round 2, FR-34):** stdlib SMTP, settings from env vars in `.env.example`, off when `ALERT_EMAIL_TO` is empty, mock sender in tests.
- **Wake limits (GQ-11 A):** P1 only, 2 wakes per key per day, about 2 h P1 awake allowance per day; admin exempt; all figures configurable.
- **Implementation note (cycle 20, no change of decision):** the meter's rate comes from the RunPod API v2 pod field `cost` (USD/h; v1 retired 2026-11-15); a missing rate fails closed and the pod is terminated (S18). See [build-plan.md section 6](../build-plan.md).

# ADR-0002: Priority queue and scheduling

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | full | queue/scheduling mechanism, queue thresholds | 2026-11-20 | pending (OQ-2, OQ-3, OQ-5 applied) |

## Context
- P0 always first, FIFO; P1 only on spare capacity; aging and fairness only within P1, never ahead of P0 (OQ-2, OQ-3, OQ-5). No preemption (FR-18).
- Recommended CPU host (ADR-0001 A) makes one request take minutes, so thresholds are set per deploy profile.
- Must be testable on a Mac with the mock (FR-29) and callable in-process for M2.

## PRD Requirements Served
FR-13, FR-14, FR-15, FR-16, FR-17, FR-18, FR-19, FR-26, NFR-1, NFR-2, NFR-5, NFR-10, NFR-11 (PRD v2)

## Reference Use Cases Affected
- DebatingAgents: helps - reserved P0 slot means a turn never waits behind invited users.
- TextAuditAI: helps - P0 wait is near zero, so all time goes to generation.
- EnglishUnseenTutorAgent: neutral - parallel sessions share P0 FIFO; a third concurrent session waits.

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: In-process strict two-level FIFO | asyncio code | $0 / $0 | none | low | 12 |
| B: A + P0 reserved slot + P1 per-key fairness | same, about 50 more lines | $0 / $0 | none | low | 12 |
| C: Engine-native priority (vLLM) | engine flag | $0 / $0 | low | med | 9 |
| D: External queue (Redis or broker) | +1 process | $0 / $0 | med | low | 6 (banned) |

- **A:** simplest viable; one invited key can fill all P1 capacity, and with 2 CPU slots P1 can block both.
- **B:** P1 may hold at most `P1_MAX_SLOTS` (CPU 1 of 2), so a new P0 starts at once unless all slots run P0; P1 picks the oldest request whose key has none running.
- **C:** ties us to vLLM (poor CPU fit), no per-key fairness, untestable with the mock. L1 1, L5 1, L6 1.
- **D:** a broker for at most about 100 in-memory items. Ban list. L1 0, L2 0.

**Proposed thresholds (CPU profile; GPU profile in [design.md section 3](../design.md)):** P0 depth 20, wait 300 s; P1 depth 10, wait 120 s; slots 2, P1 slots 1, 1 in-flight per P1 key; request timeout 600 s (client may lower). **Warm-up (fixed):** P1 gets `model_warming` + retry-after; P0 queues, and a P0 wait that expires while still warming returns `model_warming`, not `queue_wait_timeout`.

## M2 Impact
- Scheduler is a plain async `submit(job, identity, session_id)`; an M2 agent runtime calls it in-process. Extension point: yes, keep this interface.
- A lower open-link tier is a config row.

## Recommendation
Option B with the CPU-profile thresholds. About 50 extra lines buy immediate P0 starts (NFR-2) and fair sharing among invited users, with no new dependency or process; on 2 slots the reserved P0 slot matters even more.

**Question:** Approve option B (in-process queue with reserved P0 slot and per-key P1 fairness) and the CPU-profile thresholds?

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S9 (part) | security-engineer | Settle quota on disconnect; `n = 1` | Accepted | Cancellation path already releases the slot; settle there too |
| orch | orchestrator | P0 warm-up timeouts return `model_warming` | Accepted | Matches FR-26: the cause is warm-up, not load |

## Disputed - for Human Decision
(none)

## Decision

# ADR-0002: Priority queue and scheduling

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Accepted | full | queue/scheduling mechanism, queue thresholds | 2026-11-20 | Gate 2 answers round 1 GQ-2 (option B); round 2 GQ-2 (4 slots, P1 at most 3) |

## Context
- P0 always first, FIFO; P1 only on spare capacity; aging and fairness only within P1, never ahead of P0 (OQ-2, OQ-3, OQ-5). No preemption (FR-18).
- The recommended host is now a 24 GB GPU woken on demand (ADR-0001 A), so the slot count rises and the queue also absorbs the cold start.
- Must be testable on a Mac with the mock (FR-29) and callable in-process for M2.

## PRD Requirements Served
FR-13, FR-14, FR-15, FR-16, FR-17, FR-18, FR-19, FR-21 (P1 wake limits at admission), FR-26, NFR-1, NFR-2, NFR-5, NFR-10, NFR-11 (PRD v4)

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

**Thresholds (GPU profile, ADR-0001 A; other profiles in [design.md section 3](../design.md)):** slots **4** (changed from the approved 2: the A5000 holds 4 x 8k context with q8_0 KV cache next to the 18.6 GB model), P1 max slots 3 (one reserved for P0), 1 in-flight per P1 key; waits unchanged as approved: P0 depth 20, wait 300 s; P1 depth 10, wait 120 s; request timeout 120 s (client may lower). P0's 300 s wait covers the 1.5-4 min cold start. **Warm-up and asleep:** a request arriving while the engine host is asleep triggers a wake; P1 gets `model_warming` + retry-after; P0 queues, and a P0 wait that expires while still warming returns `model_warming`, not `queue_wait_timeout`. On ADR-0001 B (T4, 8B model) the value stays 2.

## M2 Impact
- Scheduler is a plain async `submit(job, identity, session_id)`; an M2 agent runtime calls it in-process. Extension point: yes, keep this interface.
- A lower open-link tier is a config row.

## Recommendation
Option B (approved) with 4 slots on the recommended GPU host and the approved waits. About 50 extra lines buy immediate P0 starts (NFR-2) and fair sharing among invited users, with no new dependency or process.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S9 (part) | security-engineer | Settle quota on disconnect; `n = 1` | Accepted | Cancellation path already releases the slot; settle there too |
| orch | orchestrator | P0 warm-up timeouts return `model_warming` | Accepted | Matches FR-26: the cause is warm-up, not load |
| S12 (part) | security-engineer | P1 wake limits checked at admission | Accepted | Approved as GQ-11 A; checks sit before the scheduler triggers a wake (design 7.3) |

## Disputed - for Human Decision
(none)

## Decision
- **Chosen:** option B. 4 engine slots on the GPU host, P1 at most 3 (one always free for P0), 1 in-flight per P1 key; P0 depth 20 / wait 300 s, P1 depth 10 / wait 120 s (GQ-2, round 2). All configurable.
- While the engine wakes, P0 waits in the queue and P1 gets `model_warming` with retry-after (GQ-8).

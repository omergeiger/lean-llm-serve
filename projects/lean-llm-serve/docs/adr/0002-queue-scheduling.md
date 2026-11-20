# ADR-0002: Priority queue and scheduling

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | full | queue/scheduling mechanism, queue thresholds | 2026-11-20 | pending |

## Context
- P0 always first, FIFO; P1 only on spare capacity; aging and fairness only within P1, never ahead of P0 (OQ-2, OQ-3, OQ-5).
- Thresholds are ours to propose; PRD v2 FR-15 gives starting defaults. No running request is preempted (FR-18).
- Must be testable on a Mac with the mock engine (FR-29) and callable in-process for M2 (PRD section 11).

## PRD Requirements Served
FR-13, FR-14, FR-15, FR-16, FR-17, FR-18, FR-19, FR-26, NFR-1, NFR-2, NFR-4, NFR-5, NFR-10, NFR-11 (PRD v2)

## Reference Use Cases Affected
- DebatingAgents: helps - reserved P0 slot keeps moderator decisions near-instant under invited load.
- TextAuditAI: helps - P0 rarely waits, so the 60 s budget goes to generation.
- EnglishUnseenTutorAgent: helps - parallel sessions share 4 slots FIFO within P0.

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: In-process strict two-level FIFO | asyncio code in the service | $0 / $0 | none | low | 12 |
| B: A + P0 reserved slot + P1 per-key fairness | same, about 50 more lines | $0 / $0 | none | low | 12 |
| C: Engine-native priority (vLLM `--scheduling-policy priority`) | engine flag + service passthrough | $0 / $0 | low | med (vLLM only) | 9 |
| D: External queue (Redis or a broker) | +1 process | $0 / $0 | med | low | 6 (banned) |

- **A:** simplest viable. Service holds `ENGINE_SLOTS=4`; P0 FIFO first, P1 FIFO when P0 is empty. One invited key can fill all P1 capacity.
- **B:** P1 may use at most 3 of 4 slots, so a new P0 starts at once unless 4 P0s are running; P1 picks the oldest request whose key has fewer than 1 running (FIFO = aging, per-key cap = fairness).
- **C:** pushes ordering into the engine. Ties us to vLLM (ADR-0001 recommends llama.cpp), cannot express per-key fairness, and cannot be tested with the mock. L1 1, L5 1, L6 1 (logic split across two places).
- **D:** a broker for an in-memory queue of at most 100 items. Ban list. L1 0, L2 0.

**Proposed thresholds (all configurable, per tier):**

| Setting | P0 | P1 |
|---|---|---|
| Max queue depth | 50 | 20 |
| Max queue wait | 45 s | 30 s |
| Slots usable | 4 | 3 (`P1_MAX_SLOTS`) |
| In-flight per key | unlimited | 1 |
| Retry-after (queue full / wait timeout) | 5 s | estimated wait, clamped 5-120 s |
| While model is warming | queue within wait limit | `model_warming`, retry-after = expected remaining load time |

Total request time default 120 s; clients may lower it (FR-17). Formula and details: [design.md section 3](../design.md).

## M2 Impact
- The scheduler is a plain async `submit(job, identity, session_id)`; HTTP is one caller. An M2 agent runtime calls it in-process, so all of a loop's model calls share one tier, budget and usage record. Extension point: yes, leave this interface.
- Tiers come from the configured ordered list, so a lower open-link tier is a config row.

## Recommendation
Option B. It adds about 50 lines to the simplest option and buys immediate P0 starts (NFR-2, NFR-4) and fair sharing among invited users, with no new dependency or process.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|

## Disputed - for Human Decision
(none)

## Decision

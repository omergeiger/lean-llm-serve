# ADR-0001: Serving stack - hosting, engine, model, idle shutdown and budget numbers

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | full | hosting, engine, model, idle shutdown N, budget values | 2026-11-20 | pending |

## Context
- One host, one open-weight model, OpenAI-compatible API, at least 30 tok/s warm, schema-constrained JSON (PRD v2 FR-1, FR-3, NFR-3).
- Idle shutdown after N minutes (FR-27), but lean footprint wins: no always-on wake component (Gate 1 round 2 guidance). Budget cap, warn threshold and behavior-at-cap are ours to propose (OQ-5).
- Model must allow tool-call output and 16k+ context for M2 (PRD section 11).
- All options use llama.cpp `llama-server` + Qwen3-30B-A3B-Instruct-2507 Q4_K_M (Apache 2.0, about 18.6 GB) unless noted. Sizing, engine comparison and cost tables: [design.md sections 5-7](../design.md).

## PRD Requirements Served
FR-1, FR-3, FR-5, FR-6, FR-16, FR-22, FR-26, FR-27, FR-30, FR-31, NFR-3, NFR-4, NFR-6, NFR-7, NFR-8, NFR-9 (PRD v2)

## Reference Use Cases Affected
- DebatingAgents: helps - 50-80 tok/s and streaming keep turns interactive; cold start hurts the first turn after idle.
- TextAuditAI: helps - grammar-constrained JSON plus a 30B-class MoE for exact quoting, within 60 s.
- EnglishUnseenTutorAgent: helps - temperature passes through; JSON can become schema-enforced.

## Options
| Option | Footprint | Monthly cost (idle / typical 90 h) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: AWS EC2 g6.xlarge (L4 24 GB), stop on idle | 1 VM, 2 containers, SQLite | $15 / $87 | low-med: GPU quota request, manual/scheduled wake | low | 10 |
| B: RunPod GPU pod (L4 24 GB), stop on idle | 1 pod, 2 processes, SQLite | $16 / $56 | med: GPU may be unavailable on resume; proxy timeout | low | 10 |
| C: Hetzner GEX44 dedicated (20 GB), always-on, gpt-oss-20b | 1 server, 2 containers, SQLite | $200 / $200 | low: no wake, no cold starts | low | 9 |
| D: Modal serverless (L4), scale to zero | 1 container (2 processes), Modal Volume | about $1 / $52 (after $30 credit) | med: platform SDK, volume commits | high | 9 |

- **A:** plain VM with Docker Compose. Idle watcher triggers a host poweroff (instance stops; only disk and IP billed). Wake by hand or provider schedule. Scores L3 1 (CUDA engine image about 2-3 GB), L4 1 (small fixed idle cost).
- **B:** cheapest awake hour. A stopped pod is pinned to its machine, so the GPU may be taken when you resume; this undermines idle shutdown. Same scores as A, lower reliability.
- **C:** flat, predictable bill, FR-27 satisfied by the "always-on if cheap" clause (idle shutdown off). Model must fit 20 GB, so gpt-oss-20b (reasoning tokens add latency). L4 0 (large idle cost).
- **D:** true wake-on-request with no component of ours, so FR-27 holds as written. But SQLite on a network volume, deploy defined in the platform SDK, and a ban-list question (we run the engine ourselves, so I judge it not a managed ML platform; please confirm). L1 1, L5 1.
- **Engine within any option:** vLLM is swappable through the same HTTP adapter, but its image is about 8-10 GB and cold start is slower; its batching advantage is unused at this volume. Ollama adds a model-manager layer for no gain.

**Proposed numbers (option A):** cap $150/month; warn 70% ($105, status only); P1 cutoff 85%; at 100% refuse all generation and stop the host (ADR-0004). Idle N = 30 min. Idle-cost target at most $20/month (NFR-7). Cold-start limit 5 min from wake to ready (NFR-6). Model download about 18.6 GB on the cloud host needs approval under the 2 GB rule.

## M2 Impact
- Qwen3-30B-A3B is tool-call trained with long native context; `--jinja` chat templates are on now. Eases tool calls and memory.
- Engine adapter is plain OpenAI-compatible HTTP, so a second engine or model later is a config change. Extension point: yes, the `Engine` interface (no implementation beyond llama.cpp and mock).
- D would make an in-process agent runtime subject to platform container limits; A-C do not constrain M2.

## Recommendation
Option A. Lowest ops risk among the scale-to-zero-ish options, plain VM with near-zero lock-in, and a typical month well under the proposed $150 cap. It needs no always-on wake component, so it accepts weaker idle behavior: manual or scheduled wake, connection errors while stopped, about 4 min cold starts (PRD change request on FR-27). If you would rather keep FR-27 as written, choose D.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|

## Disputed - for Human Decision
(none)

## Decision

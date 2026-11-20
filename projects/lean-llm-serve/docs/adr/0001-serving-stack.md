# ADR-0001: Serving stack - hosting, engine, model and idle behavior

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | full | hosting, engine, model, idle behavior (FR-27) | 2026-11-20 | pending (Gate 2 early answers applied: budget, hosting direction, 8B CPU option, portability, CR-1) |

## Context
- Target $0 with a non-trivial open-weight model; otherwise a $10/month hard cap, money to the compute instance only; VM preferred over serverless; always-on only if cheapest (Gate 2 early answers).
- Oracle Always Free A1 is now 2 OCPU / 12 GB (was 4 / 24, halved in 2026; verified on Oracle's docs 2026-11-20), so the "4 cores, 24 GB" option no longer exists for free.
- No option at $0 or within $10 always-on reaches NFR-3 (30 tok/s). Prices, sizing, CPU estimates and sources: [design.md sections 5, 6, 13](../design.md).

## PRD Requirements Served
FR-1, FR-3, FR-5, FR-6, FR-26, FR-27, FR-30, FR-31, NFR-3 (gap, CR-2), NFR-4 (gap, CR-2), NFR-6, NFR-7, NFR-9 (PRD v2)

## Reference Use Cases Affected
- DebatingAgents: hurts on speed - moderator decision about 45-65 s; streamed turns at 3-5 tok/s are near reading speed; prompt cache keeps the growing transcript cheap.
- TextAuditAI: hurts - 3.5-6 min per request; its own 60 s give-up must be raised by its owner. Grammar-enforced JSON still helps.
- EnglishUnseenTutorAgent: hurts on speed - 2-3.5 min per step vs 10-30 s; temperature and JSON fully supported.

## Options
All options: llama.cpp `llama-server` + Qwen3-8B Q4_K_M (5.03 GB, Apache 2.0, non-thinking), Docker Compose, SQLite. Model is a config switch (fallback Qwen3-4B-Instruct-2507, about 2x faster).

| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: Oracle Always Free A1 2 OCPU / 12 GB, CPU, always-on | 1 VM, 2 containers | $0 / $0 | low; A1 capacity can be scarce at sign-up | low | 11 |
| B: Oracle A1 Pay As You Go 3 OCPU / 12 GB, always-on | same | $7.30-9.57 / same | low; card billed | low | 10 |
| C: GCP g2-standard-4 Spot (L4), stop on idle | 1 VM, 2 containers, CUDA image | disk + IP (unverified) / about $10 for 25-30 awake h | med: manual wake, preemption, GPU quota | low | 9 |
| D: Hetzner CX33 4 shared vCPU / 8 GB, always-on | same | about $10.4 (EUR 8.99) / same | low | low | 10 |

- **A:** $0, 3-5 tok/s (estimate). Memory fits 2 slots x 8k context. Model in RAM keeps the VM out of Oracle's idle-reclaim rule. L5 1 (TLS renewal timer and profile settings).
- **B:** about 1.5x A's speed for $7.30 or $9.57 (two Oracle price pages disagree). Still misses NFR-3. L4 1.
- **C:** meets NFR-3/NFR-4 while awake (40-60 tok/s est.), but $10 buys only about 25-30 awake hours; CR-1 returns (no always-on wake component); disk and IP are paid items needing approval. L3 1, L4 1, L5 1.
- **D:** same speed as A for money; over $10 after FX; "currently unavailable" when checked. L4 1.
- Rejected: GCP e2-micro free (1 GB, trivial model only), AWS Free plan (6-month credits), Cloudflare Workers AI (managed inference, ban list). Engines: Ollama adds a manager layer; vLLM is GPU-oriented.

## M2 Impact
- Qwen3-8B is tool-call trained with 32k native context; `--jinja` is on. Eases tool calls.
- CPU speed makes multi-call agent loops slow. Extension point: yes, the `Engine` interface plus `deploy/targets/<name>/` folders, so M2 can move to a faster host by config.
- No option blocks memory or multi-agent work.

## Recommendation
Option A with Qwen3-8B. It is the only $0 option with a non-trivial model, it is always-on so CR-1 no longer applies, and the human accepted the CPU tradeoff; the speed gap is raised as CR-2. Approve the 5.03 GB model download on the cloud host (D7). If NFR-3 must hold, choose C and reopen CR-1.

**Question:** Approve option A (Oracle Always Free A1, CPU, Qwen3-8B, always-on, 5.03 GB download on the host), or pick B, C or D?

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S3 | security-engineer | Engine on internal network only; firewall 443 (80 for ACME); non-root; no Docker socket | Accepted | Engine has no auth; `internal: true` network, no published port (design section 8) |
| S2 (part) | security-engineer | Host-level max-uptime power-off | Accepted, adapted | Kept for stop-on-idle option C; off for always-on $0 host, where it would only take a free service down |

## Disputed - for Human Decision
(none)

## Decision

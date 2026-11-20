## Last Updated
2026-11-20T12:08:11Z

## Current Phase
Design

## What We Did This Cycle
- architect reworked design.md and ADR-0001 to ADR-0007 for the $0 / $10 budget, applied the early Gate 2 answers (A1 at cap, portability seams, TLS without a domain) and folded in security comments S1-S9 (S2, S3, S6 adapted; S10 rejected as out of PRD scope). Prices checked 2026-11-20. Oracle Always Free A1 is now 2 cores / 12 GB (not 4 / 24).
- security-engineer re-check: S1, S2, S3 resolved, no blocking items. Threat model updated in place (new T22-T24, R9).
- Token-shape scan over projects, by-product docs and consensus: clean, no redactions.
- Gate 2 questions issued below. Loop blocks for design decisions.
- Acknowledged directives: D1, D2, D3, D4, D5, D6, D7, D8, D9, D10

## Key Decisions
- All ADRs stay Proposed until the human answers (D4, D5). Nothing is built.
- Recommended stack: Oracle Always Free A1 CPU-only, always-on, llama.cpp, Qwen3-8B (5.03 GB download on the host, needs approval under D7), in-process queue with reserved P0 slot, hashed keys in SQLite, Let's Encrypt IP-address cert with self-signed pinned fallback, in-service cost meter, Python 3.12 + starlette/uvicorn/httpx/jsonschema.
- CR-1 (FR-27 idle shutdown) no longer applies because the recommended host is always-on. It returns only if option C (GCP L4 Spot) is chosen.
- Hosting ranking (verified 2026-11-20 unless noted): 1) Oracle free A1 $0, ~3-5 tok/s est.; 2) Oracle A1 pay-as-you-go ~$7.30-9.57 (sources disagree, unverified); 3) GCP L4 Spot ~$10 for 25-30 awake hours, 40-60 tok/s, stops when idle; 4) Hetzner CX33 ~EUR 8.99, over $10.
- Unverified: Oracle PAYG rates, GCP Spot/disk/IP prices, that a free-only Oracle account cannot be billed, fixed public IP, CPU tok/s (estimates).

## Next Action
Wait for the human to answer GQ-1 to GQ-7 and CR-2 in `## Answers`. Then the architect marks ADRs Accepted (or revises per answers) and the phase advances to Build; the PM drafts PRD v3 if CR-2 option (a) or (c) is chosen.

## Team State
Design complete and reviewed; waiting on human. No other work can proceed.
Phase gates: Gate 1 (PRD) = approved v2 | Gate 2 (Design) = awaiting human
Review ledger: PRD v2 (Approved v2) | review round 1/1 used (architect); CR-1 not applicable (always-on), CR-2 pending human | disputes: none. ADRs: round 2/2 used (security S1-S10 then re-check), no open disputes
ADR status: ADR-0001 serving-stack = Proposed, ADR-0002 queue-scheduling = Proposed, ADR-0003 auth = Proposed, ADR-0004 cost-control = Proposed, ADR-0005 language-stack = Proposed, ADR-0006 api-shape-streaming = Proposed (confirm), ADR-0007 tiers-retention = Proposed (confirm)
Build status: not started
Last quality gate: not run

## Open Questions
- GQ-1 (ADR-0001 hosting + engine + model): A) Oracle Always Free A1, CPU-only, llama.cpp, Qwen3-8B, always-on, 5.03 GB model download on the host (D7) - $0, ~3-5 tok/s; B) Oracle A1 pay-as-you-go, ~1.5x faster, ~$7-10/mo, card billed; C) GCP L4 Spot GPU, stops when idle, ~$10 for 25-30 h, 40-60 tok/s, brings CR-1 back; D) Hetzner CX33, ~EUR 8.99, over $10. Recommend A.
- GQ-2 (ADR-0002 queue): approve in-process queue with a slot reserved for P0, per-key fairness for P1, 2 slots, P0 waits up to 300 s, P1 up to 120 s? Yes / change limits. Recommend yes.
- GQ-3 (ADR-0003 auth + TLS): approve hashed keys in SQLite plus T1 (free Let's Encrypt cert for the host IP address)? T2 (self-signed, clients pin) is the fallback. Recommend T1.
- GQ-4 (ADR-0004 cost): approve in-service meter, A1 at cap (refuse all generation, stop host), $0 cap on the free host ($10 on a paid host), warn 70%, cut invited users at 85%? On the free host the real guard is a free-tier-only Oracle account plus a provider budget alert. Yes / change figures. Recommend yes.
- GQ-5 (ADR-0005 stack): approve Python 3.12 with starlette, uvicorn, httpx and jsonschema as the only runtime dependencies? Yes / alternative. Recommend yes.
- GQ-6 (ADR-0006, confirm): OpenAI-compatible chat completions with streaming in M1? Yes / defer streaming.
- GQ-7 (ADR-0007, confirm): two-tier table (P0 admin, P1 invited) and per-tier retention as in PRD v2? Yes / change.
- CR-2 (PRD change request on NFR-3 and NFR-4): no option at $0, or always-on within $10, reaches the 30 tok/s target. Estimated on option A: TextAuditAI-shaped request 3.5-6 min, DebatingAgents moderator decision 45-65 s, tutor step 2-3.5 min. Options: (a) restate targets as measured at deploy (at least 3 tok/s, moderator decision within 90 s, first streamed token within 30 s; TextAuditAI owner raises that app's timeout); (b) choose GQ-1 option C and accept limited GPU hours; (c) raise the budget. Recommend (a).
- Gate 2 approval: reply "Design approved" once GQ-1 to GQ-7 and CR-2 are answered.

## Loop Signal: block - awaiting design decisions

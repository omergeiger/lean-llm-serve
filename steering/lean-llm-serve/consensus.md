## Last Updated
2026-11-20T09:56:16Z

## Current Phase
Design

## What We Did This Cycle
- Gate 1 passed: "PRD v2 approved" is in `## Answers`. Phase moved Define -> Design. The product-manager marked the PRD `Approved v2` and logged the architect's review (R-A-1 to R-A-5) with one-line accept/reject each; no scope change.
- architect wrote `docs/design.md` and ADR-0001 to ADR-0007 (all Proposed; 0006 and 0007 are confirm ADRs). Recommendations: AWS g6.xlarge (L4) + llama.cpp + Qwen3-30B-A3B Q4 stopped when idle; two-level FIFO with a reserved P0 slot; hashed keys in SQLite; self-metered budget with hard stop; Python/Starlette.
- security-engineer reviewed PRD and ADRs and wrote `docs/threat-model.md` (21 threats). Three blocking comments for Gate 2 (S1 pre-auth protection, S2 host-level max-uptime power-off and idle-timer rules, S3 engine on internal network only and firewall rules) plus S4 to S10 non-blocking.
- The 3-agent cap was reached, so the architect has not yet folded S1 to S3 into the ADRs. Gate 2 questions are deferred one cycle so the human decides on a clean design.
- Token-shape scan over projects, by-product docs and consensus: clean, no redactions.
- Acknowledged directives: D1, D2, D3, D4, D5, D6, D7, D8, D9, D10

## Key Decisions
- All ADRs stay Proposed; nothing is built (D4, D5).
- FR-27 per the human's guidance: lean footprint wins; no always-on wake component. Raised as PRD change request CR-1 (recommend: operator wakes by hand or on schedule, connection errors while stopped, model_warming error during load, in-memory queue lost at shutdown).
- PM deferred the DNS-name assumption (R-A-4) to a PRD v3, since approved versions are not edited in place. Hourly prices in the ADRs are from memory and must be verified before Gate 2.

## Next Action
Architect (first, per phase rule): fold security comments S1 to S3 (blocking) and S4 to S10 into the ADRs and design.md; accept or reject each with a one-line reason; fix warm-up error semantics (P0 warm-up timeouts return `model_warming`) and the budget-cap-shutdown versus NFR-8/NFR-10 tension; verify price figures. Security-engineer re-checks once. Then the orchestrator turns every Proposed ADR plus CR-1 into Gate 2 Open Questions and ends with a block signal for design decisions.

## Team State
Architect and security-engineer first-round reviews complete. No other work can proceed past the ADRs; no engineer work is allowed before Gate 2.
Phase gates: Gate 1 (PRD) = approved v2 | Gate 2 (Design) = pending
Review ledger: PRD v2 (Approved v2) | review round 1/1 used (architect); CR-1 pending human | disputes: none. ADRs: round 1/2 used (security S1-S10), architect revision pending
ADR status: ADR-0001 serving-stack = Proposed, ADR-0002 queue-scheduling = Proposed, ADR-0003 auth = Proposed, ADR-0004 cost-control = Proposed, ADR-0005 language-stack = Proposed, ADR-0006 api-shape-streaming = Proposed (confirm), ADR-0007 tiers-retention = Proposed (confirm)
Build status: not started
Last quality gate: not run

## Open Questions
(none this cycle - Gate 2 questions are issued next cycle after the architect revises the ADRs.) Heads-up on what is coming: serving stack (recommend AWS L4 + llama.cpp + Qwen3-30B-A3B, includes approving an ~18.6 GB model download on the cloud host), queue policy, auth, cost cap (recommend $150/month, warn 70%, hard stop 100%), stack, and CR-1 on FR-27.

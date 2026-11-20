## Last Updated
2026-11-20T09:11:30Z

## Current Phase
Define

## What We Did This Cycle
- product-manager read the three reference use cases (read-only) and drafted PRD v1 at projects/lean-llm-serve/docs/prd.md (29 FRs, 12 NFRs, M1 and M2+ roadmap, M2 extension points in FR-29, status Awaiting approval).
- PRD v1 submitted to Gate 1 without a prior architect/security review round (round 0 of 2 used); reviewers get one round on any revised version after human feedback.
- Token-shape scan over projects, by-product docs and consensus: clean, no redactions.
- Acknowledged directives: D1, D2, D3, D4, D5, D6, D7, D8, D9, D10

## Key Decisions
- Submit PRD v1 to Gate 1 now so the human can steer scope early; hosting, engine, models and stack stay undecided for Design (D5).
- Proposed tiers: DebatingAgents P0, TextAuditAI P0, EnglishUnseenTutorAgent P1.

## Next Action
Human: answer the Open Questions below and approve or give feedback on PRD v1 in `## Answers`. Then the product-manager revises (if feedback) with one architect and security-engineer review round, or the architect starts Design (if "PRD v1 approved").

## Team State
PM finished PRD v1; no other work can proceed before Gate 1.
Phase gates: Gate 1 (PRD) = awaiting human | Gate 2 (Design) = pending
Review ledger: PRD v1 (Awaiting approval) | review round 0/2 | disputes: none
ADR status: none drafted
Build status: not started
Last quality gate: not run

## Open Questions
1. Approve PRD v1? Options: "PRD v1 approved" / feedback for a v2. Team recommendation: approve after answering OQ-1 to OQ-10 (answers may be folded in by the PM as v2 if you prefer).
2. OQ-1 Outside users: (A) up to 10 known people, keys by hand; (B) invited group up to ~50; (C) public signup. Recommend A.
3. OQ-2 Priority assignment: (A) fixed per key; (B) per-key default and max, request may ask up to the max; (C) caller picks freely. Recommend B.
4. OQ-3 Starvation protection: (A) strict order; (B) promote one tier after a wait, never into P0; (C) reserved share for lower tiers. Recommend B.
5. OQ-4 Default outside-user limits: (A) 10 req/min and 100k tokens/day; (B) 30/min and 500k/day; (C) none per key, only the global budget. Recommend A.
6. OQ-5 Monthly budget and cap: (A) $50, warn at 80%, at cap refuse outside users, serve owner to 110%, then refuse all; (B) same at $150; (C) stop everyone at cap. Recommend A's behavior, dollar figure yours (tied to OQ-10).
7. OQ-6 API style: (A) OpenAI-compatible chat-completions; (B) Anthropic Messages style; (C) custom. Recommend A (interface only, no closed backend).
8. OQ-7 Streaming in M1: (A) optional per request; (B) later. Recommend A if the engine makes it cheap, else B.
9. OQ-8 Content retention: (A) never store prompts or replies, metadata 30 days; (B) also owner content 7 days; (C) all 30 days. Recommend A.
10. OQ-9 Models served at once: (A) one general; (B) one general plus one small fast; (C) several swapped on demand. Recommend A.
11. OQ-10 Idle behavior: (A) always on; (B) shut down after N idle minutes, accept cold start; (C) on during set hours. Recommend B if the provider makes it simple, else C.

## Loop Signal: block - awaiting PRD approval

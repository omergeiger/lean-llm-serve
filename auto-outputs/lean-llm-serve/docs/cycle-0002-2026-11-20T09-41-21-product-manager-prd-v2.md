# Product-manager turn, cycle 2: PRD v2

Task: fold the Gate 1 round 1 answers (OQ-1 to OQ-10) into PRD v2, close the open questions, resubmit to Gate 1. No architect or security review before the gate (human instruction; zero review rounds).

## Result
- `projects/lean-llm-serve/docs/prd.md` is now v2, status Awaiting approval. All 16 required sections present. OQ-1 to OQ-10 closed in the document. Requirements renumbered FR-1 to FR-33, NFR-1 to NFR-13.

## Main changes from v1
- Users: 10 invited keys at launch, configurable up to 100 (FR-12, NFR-11).
- Tiers: P0 admin, P1 invited, fixed by key. P2 and per-request tier choice removed. Room for a later open-link tier (FR-10, FR-19).
- Queue: admin always first; aging and fairness only within P1; nothing promoted into or ahead of P0 (FR-13, FR-14). P1 served on spare capacity, else delayed within a wait limit or rejected with retry-after (FR-15). Proposed starting thresholds: P0 max wait 45 s; P1 max wait 30 s, max 20 queued.
- Limits: invited defaults 10 req/min, 100k tokens/day; admin no per-key quota by default; all configurable (FR-21).
- Budget: dollar cap, warn threshold and cap behavior handed to the architect's hosting/cost ADR (FR-22). PRD floor: invited users never cut off later than admin.
- API: OpenAI-compatible chat-completions; streaming only if the engine gives it cheaply (FR-5). One general model.
- Retention: P0 content 30 days, P1 content never, metadata 30 days for all (FR-24, FR-25, SM-7).
- Idle shutdown after N configurable minutes, cold starts accepted (FR-27, NFR-6).
- EnglishUnseenTutorAgent moved to P0 (all reference apps use admin keys).

## Hand-offs to the architect (Design)
1. Hosting, engine (settles streaming), model, language/stack.
2. Monthly cap, warn threshold, cap behavior, cost estimates per hosting option.
3. Idle N default, cold-start time, wake-on-request mechanism (riskiest: FR-27 vs NFR-9 footprint; if no option fits, raise a PRD change request).
4. Final queue thresholds; whether to reserve engine capacity for admin.
5. Protection and purge of stored admin content (security-engineer review).

## Review / disputes / blockers
None.

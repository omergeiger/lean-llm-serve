# Cycle 48 - product-manager - PRD v7 draft

Wrote PRD v7 (status `Draft - in review`) in docs/prd.md per O9 and the Gate 1 answers on v6. Created docs/archive/m3-candidates.md (tentative M3, not requirements; re-evaluated after M2 ships) holding the v6 section 3.6, removed requirements (FR-59, FR-61..72, FR-74), US-21..23, old NFRs/SM-11/SM-13, OQ-20..23 and 11 review rows.

- Scope: apps own loops and tools; service runs none. One M2 (no a/b split). Switches (FR-54) sessions and tool calling, off by default.
- Sessions FR-55..58 (all tiers, per-key isolation, trimming in large steps), FR-56 session_id stored as sent, FR-60 client-run tool calling (P0 and P1), FR-77 prefix reuse, FR-78 engine slots/context from env (config B, fallback C), FR-79 per-tier retention 0..90 default 30, FR-73 UI history for all tiers, FR-75/76 tests and docs.
- NFR-21..26 and SM-11..15 reworked (SM-11 is a replay harness that drives its own loop).
- Proposed OQ-26 (expiry rule, rec a) and OQ-27 (sessionless P1 content, rec a).
- No M1/M1.5 requirement, code, deploy file or runbook changed. Disputes: none.

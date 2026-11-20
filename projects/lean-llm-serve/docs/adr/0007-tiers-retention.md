# ADR-0007: Two tiers by key, per-tier retention

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | confirm | priority tiers, data retention | 2026-11-20 | Answers OQ-2, OQ-3, OQ-8 |

**Context:** OQ-2 fixes two tiers by key (P0 admin, P1 invited) with room for a later open-link tier; OQ-8 fixes retention (P0 content 30 d, P1 content never, metadata 30 d for all).
**Serves:** FR-10, FR-19, FR-24, FR-25, SM-7 (PRD v2). **Use cases:** all three are P0 and keep content 30 d for debugging (helps).

| Option | Footprint | Monthly cost | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| Ordered tier table in config (name, queue limits, quota defaults, `content_days`, `metadata_days`); tier set on the key | config + 2 SQLite tables | $0 / $0 | low | low | 12 |

- P1 (`content_days = 0`) content is never written to the store, logs or error reports; an hourly sweeper deletes rows past their period.

**M2 Impact:** a lower tier or session/memory retention is a config row or migration, not an API change. **Recommendation:** confirm.

## Decision

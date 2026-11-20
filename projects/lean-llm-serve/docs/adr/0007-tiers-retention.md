# ADR-0007: Two tiers by key, per-tier retention

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | confirm | priority tiers, data retention | 2026-11-20 | Answers OQ-2, OQ-3, OQ-4, OQ-8; GQ-7 confirmed (Gate 2 answers round 1) |

**Context:** two tiers by key (P0 admin, P1 invited, up to 10 users, 100 by config), aging within P1 only; P1 defaults 10 req/min and 100k tokens/day; retention P0 content 30 d, P1 never, metadata 30 d.
**Serves:** FR-10, FR-19, FR-21, FR-24, FR-25, SM-7 (PRD v2). **Use cases:** all three are P0 and keep content 30 d for debugging (helps).

| Option | Footprint | Monthly cost | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| Ordered tier table in config (name, queue limits, quotas, `content_days`, `metadata_days`); tier set on the key | config + 2 SQLite tables | $0 / $0 | low | low | 12 |

- P1 content is never written to store, logs or error reports; hourly sweeper; `secure_delete` on; missing `content_days` = 0 and fails startup validation (S7).

**M2 Impact:** a lower tier or session/memory retention is a config row or migration. **Recommendation:** confirm. **Question:** Confirm the two-tier table and per-tier retention as configured defaults?

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S7 | security-engineer | Retention fails closed; secure delete | Accepted | Cheap and protects the P1 promise |

## Decision

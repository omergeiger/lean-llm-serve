# ADR-0007: Two tiers by key, per-tier retention

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Accepted | confirm | priority tiers, data retention | 2026-11-20 | Answers OQ-2, OQ-3, OQ-4, OQ-8; GQ-7 confirmed (round 1); wording per GQ-12 (round 2) |

**Context:** two tiers by key (P0 admin, P1 invited, up to 10 users, 100 by config), aging within P1 only; P1 defaults 10 req/min and 100k tokens/day; retention P0 content 30 d, P1 content not stored by the service, metadata 30 d; invited-user onboarding discloses that prompts are processed by a third-party GPU provider (GQ-12).
**Serves:** FR-10, FR-19, FR-21, FR-24, FR-25, FR-32, SM-7 (PRD v4). **Use cases:** all three are P0 and keep content 30 d for debugging (helps).

| Option | Footprint | Monthly cost | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| Ordered tier table in config (name, queue limits, quotas, `content_days`, `metadata_days`); tier set on the key | config + 2 SQLite tables | $0 / $0 | low | low | 12 |

- P1 content is never written to store, logs or error reports; hourly sweeper; `secure_delete` on; missing `content_days` = 0 and fails startup validation (S7).

**M2 Impact:** a lower tier or session/memory retention is a config row or migration. **Recommendation:** confirm.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S7 | security-engineer | Retention fails closed; secure delete | Accepted | Cheap and protects the P1 promise |

## Decision
Confirmed (GQ-7): two tiers by key (P0 admin, P1 invited) and per-tier retention as configured defaults; P1 promise worded "not stored by the service" (GQ-12).

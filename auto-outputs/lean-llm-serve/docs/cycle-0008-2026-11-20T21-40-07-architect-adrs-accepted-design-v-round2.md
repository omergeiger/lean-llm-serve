# Architect turn: apply Gate 2 round 2 answers (cycle 8)

- ADR-0001 to ADR-0007 set to Accepted with Decision sections citing GQ answers; references point to PRD v4.
- design.md rewritten: new 7.2 (budget email alerts via stdlib smtplib, app password as 0400 file, once per stage per month persisted in SQLite, up to 4 attempts, failure isolated), 7.3 (P1 wake limits), single-flight wake and WAKE_TIMEOUT_S=480 in 5.2, new tables (wakes, alerts, audit, awake_daily), section 10 now "PRD v4 alignment, no change requests", section 14 review ledger.
- S11-S21 each answered once: all accepted except the external uptime monitor part of S16 (needs third-party account, D3) and the --force part of S17 (cap raise is the only way past it).
- human-briefs/providers.md linked from design sections 6 and 13; open items resolved. deploy/RUNBOOK.md does not exist yet; runbook items listed in design.md section 11 for the infra-engineer.
- No new runtime dependency. No PRD change requests. Noted a literal FR-21 reading: once the P1 allowance is used, P1 is refused even while admin traffic keeps the GPU up.

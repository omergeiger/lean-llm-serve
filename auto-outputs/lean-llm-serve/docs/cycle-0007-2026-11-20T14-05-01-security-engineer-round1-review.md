# Cycle 7 - security-engineer - review of revised ADRs

Source: security-engineer report. Comments S11-S21 on changed sections (1 round, AP2). No ADR edited by the reviewer.

- Blocking: S11 wake correctness (single-flight, orphan adoption after create errors, WAKE_TIMEOUT_S); S12 invited user can force expensive wakes (per-key wakes/day, global P1 awake allowance).
- Medium: S13 provider key blast radius (cap credit at $20, file secret, rotation); S14 provider proxy sees plaintext (human must accept; reword P1 promise as "not stored by the service"); S15 engine URL built from pod id; S16 gateway single point; S17 cap bypass and terminate retries; S19 EngineHost power-action rules.
- Low: S18 meter accuracy, S20 weights/image pinning, S21 readyz and prompt cache accepted.
- threat-model.md rewritten in place for the split topology (T25-T34 new, R1-R14 re-rated).

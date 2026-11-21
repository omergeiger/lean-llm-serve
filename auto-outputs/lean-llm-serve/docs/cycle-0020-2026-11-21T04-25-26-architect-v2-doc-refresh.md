# Architect: doc refresh for step 6
- ADR-0001 and ADR-0004 got one-line v2 implementation notes (status stays Accepted).
- design.md: v2 references, `--flash-attn on`, usage_daily.wakes note removed (AD-7), runbook key scopes.
- build-plan: step 6 done; steps 7 and 8 scope confirmed; admin socket and `lls engine` moved to step 8 (stdlib Unix socket DATA_DIR/admin.sock, 0600, JSON lines, audited).
- Inconsistency left: design 7.1 says ENGINE_MAX_USD_H is the meter fallback while code fails closed.

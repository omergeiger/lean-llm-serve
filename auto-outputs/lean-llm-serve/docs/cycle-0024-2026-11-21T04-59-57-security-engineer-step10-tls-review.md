# Security-engineer: step 10 TLS review
- Blocking, fixed: TLS_HOSTNAME SAN injection into openssl -addext (now validated IP or DNS name, else TLSError); stdin=DEVNULL.
- Fixed: loose pre-existing selfsigned key now unlinked first, dir forced 0700; selfsigned startup warning.
- threat-model.md section 11 added; T9, T23 mitigated; R25 (two-step swap), R26 (selfsigned allowed on public listener, Medium), R27 (no expiry check), R28 (key owner not checked).
- Tests 488 passed; ruff clean.
- Recommendation: keep selfsigned as public T2 fallback with warning; runbook says never steady state.

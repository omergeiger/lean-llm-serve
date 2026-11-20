# Security-engineer, cycle 11: wake path review

- Blocking fixed: `$ref` (e.g. `#/const`) bypassed the pattern ban (16 s stall measured); data keywords now scanned when any ref keyword is present.
- Fixed: failed-wake cooldown (retry-after, max 300 s, request-caused wakes only), host_lost single-flight status call, reconcile runs as background task and skips own pods, rate check before token counting, count_tokens falls back to estimate, UTF-8 bytes/3 estimate, trust_env=False, health body not buffered, warning for static engine key over plain http.
- Recorded T38-T42, R17-R19; T42 is a step-5 must-do (P1 idle touch and wake limits).
- Clean: SSRF, credential handling, error leakage, /readyz, tokenize never wakes, orphan regex.
- Tests: `.venv/bin/python -m pytest -q` -> 299 passed in 0.85s; `.venv/bin/ruff check .` -> All checks passed!
- Question: should P0 be exempt from the failed-wake cooldown (currently not).

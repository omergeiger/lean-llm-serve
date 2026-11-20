# Security-engineer, cycle 10: auth review
Fixed: quota bypass on non-stream disconnect, SSE slot/quota leak, unbounded throttle map, deep-JSON RecursionError (now 400), `lls keys revoke` name/id collision, AUTH_MODE=test now needs loopback host.
Verified: key hashing, revoke window (30s cache < 60s), no secret logging, pre-auth guard, TLS guard.
Open (docs/threat-model.md s7): ReDoS via schema `pattern` (step 3: refuse or bound), tokenize before rate-limit (must not wake GPU in step 4), IPv6 /64 rotation, CLI integer overflow.
Tests: `.venv/bin/python -m pytest -q` -> 205 passed in 0.62s.

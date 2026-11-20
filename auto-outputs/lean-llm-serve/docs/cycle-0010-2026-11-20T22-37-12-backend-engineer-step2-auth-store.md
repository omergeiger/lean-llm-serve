# Backend-engineer, cycle 10: build step 2
Built SQLite store (WAL, 0600), hashed keys (lls_ + 256 bits, SHA-256 stored), `lls keys` CLI, pre-auth guard (body cap, per-IP throttle), limits (FR-7 input, rpm, daily-token reserve/settle), structured-output validation, MAX_INVITED_KEYS and MODEL_CONTEXT_TOKENS config, TLS_MODE=off guard, editable install, .gitignore additions, FR-17 test.
Tests: `.venv/bin/python -m pytest -q` -> 201 passed in 0.61s. No new runtime deps.
Assumed decisions: inline SQL migrations; usage_daily has requests/tokens only until step 5; __main__ refuses TLS modes other than off until step 10; input over limit = 413 request_too_large; json_object unsupported; quota settle rules (refund on failure, charge on disconnect).

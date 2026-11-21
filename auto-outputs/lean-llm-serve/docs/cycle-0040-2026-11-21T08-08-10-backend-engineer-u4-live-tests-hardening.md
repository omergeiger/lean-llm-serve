# Backend-engineer: M1.5 U4 and U3 hardening

- Added tests/integration/test_ui_live.py (5 live-server tests, about 14 s): SM-10 stop while running and while queued (20 trials each), SM-9 P1 (same rows as non-UI client, no content, canary absent from DATA_DIR), SM-9 P0 (completed turn stored, stopped turn not), SM-8 local (CSP, x-lls-tier, [DONE]).
- tests/smoke.sh also checks /chat CSP and x-lls-tier on /v1/models.
- Hardening: method="post" on both forms; authHeaders() throws on null or empty key; TurnGate (conversation.mjs) with stale-turn guards in app.mjs.
- Tests: pytest 831 passed, 1 deselected; node 93 pass, 0 fail; ruff check and format clean; smoke OK.
- No new dependencies.
- Interpretations: SM-10 uses ENGINE_SLOTS=2 with P1_MAX_SLOTS=1 (config minimum is 2); Stop simulated by closing the connection; "admitted" means no 429 within 2 s.

# Backend-engineer turn - build step 1 (cycle 9)
- Built skeleton: pyproject, pinned requirements, .env.example, config, errors, mock engine, scheduler (P0 reserved slot, P1 fairness), chat-completions with SSE, models/health, test-only auth.
- Tests: `.venv/bin/python -m pytest -q` -> 101 passed in 0.26s. Live smoke run stopped afterwards.
- Assumed: Starlette TestClient replaced by httpx.ASGITransport (AD-3 amended); explicit disconnect handling; token cap defaults P0 2048 / P1 1024 out, 6144 in (to confirm); x-lls-timeout-s header; non-text response_format refused until step 3.
- Open: TLS_MODE=off guard in steps 2/10.

## Last Updated
2026-11-20T22:37:12Z

## Current Phase
Build

## What We Did This Cycle
- Backend-engineer built step 2: SQLite store, hashed API keys, `lls keys` CLI, pre-auth guard (body cap, per-IP throttle), request validation and limits (input cap, requests/min, daily-token reserve and settle), structured-output validation. Real auth replaces the test-only path (test resolver stays behind AUTH_MODE=test). QA step-1 fixes done: editable install and run command, .gitignore, FR-17 test, TLS_MODE=off guard.
- Security-engineer reviewed auth and fixed: quota bypass on client disconnect, SSE slot and quota leak, unbounded throttle map, deep-JSON 500, revoke name/id collision, test-auth now needs a loopback host. Open items recorded in docs/threat-model.md section 7 (schema `pattern` ReDoS, tokenize-before-rate-limit, IPv6 throttle rotation, CLI overflow).
- QA-reviewer gated steps 1-2: `.venv/bin/python -m pytest -q` -> 206 passed in 0.64s; leanness 12/12; secret and token-shape scans clean; smoke run on mock engine OK and stopped. Failing items: no linter (item 2), docs not yet written (item 7). Full-MVP advance to Harden: HOLD.
- Architect not run (not a phase start; plan unchanged). Token-shape scan over projects, by-product docs and consensus: clean, no redactions.
- Acknowledged directives: O3, D1, D2, D3, D4, D5, D6, D7, D8, D9, D10

## Key Decisions
- Steps 1-2 accepted on code and tests; architecture unchanged.
- Runtime deps unchanged (starlette, uvicorn, httpx, jsonschema).
- `__main__` fails closed: no TLS mode other than off until step 10; real server needs steps 4-6 to run with a real engine.

## Next Action
Cycle 11, build step 3-4 per build-plan.md: backend-engineer adds the engine adapter for llama.cpp and the host-control interface (wake, model_warming, chars/3 estimate while asleep, tokenize must never wake the GPU); refuse or bound schema `pattern` (ReDoS); decide linter (ruff, dev-only, project venv) and add it. Security-engineer reviews wake-path, qa-reviewer gates.

## Team State
Steps 1-2 done and gated. No blockers, no disputes. Docker not checked yet (needed from step 11).
Phase gates: Gate 1 (PRD) = approved v4 | Gate 2 (Design) = approved
Review ledger: PRD v4 (Approved v4) | review round 0/1 | disputes: none
ADR status: ADR-0001 serving-stack = Accepted, ADR-0002 queue-scheduling = Accepted, ADR-0003 auth = Accepted, ADR-0004 cost-control = Accepted, ADR-0005 language-stack = Accepted, ADR-0006 api-shape-streaming = Accepted, ADR-0007 tiers-retention = Accepted
Build status: step 1 (skeleton, mock engine, scheduler, chat API, streaming): done | step 2 (store, keys, guard, limits, CLI): done | step 3 validation/limits: mostly done in step 2, ReDoS item left | steps 4-13: not started
Last quality gate: PASS on code/tests scoped to steps 1-2 (cycle 10); FAIL items: no linter, docs not written (scheduled)

## Assumed Decisions - pending human review
- AD-1 (c9): src layout, package lean_llm_serve, setuptools build backend only. Implemented in step 1.
- AD-2 (c9): exact pins in requirements.txt incl. transitive deps; hashes added at Dockerfile step.
- AD-3 (c9, amended): no async pytest plugin and no Starlette TestClient; tests use httpx.ASGITransport.
- AD-4 (c9): test-only AUTH_MODE=test, refused unless LLS_TEST_MODE=1 (c10: and loopback LISTEN_HOST).
- AD-5 (c9): streaming moved into step 1.
- AD-6 (c9): DEPLOYMENT_ID must match [a-z0-9-]{1,32} (S22).
- AD-7 (c9): wake limits counted from the wakes table only (S24); design.md section 4 usage_daily.wakes is stale, fix at Harden.
- AD-8 (c9): `lls` CLI uses argparse.
- AD-9 (c9): FR-7 token caps guessed: output P0 2048 / P1 1024, input 6144, all configurable; to confirm.
- AD-10 (c9): `x-lls-timeout-s` header can only shorten the request deadline (FR-17).
- AD-11 (c9, superseded c10): non-text response_format refused until step 3; now json_schema accepted, json_object refused as unsupported_feature.
- AD-12 (c9): no linter for now; compileall substitutes. Superseded plan in c11: ruff as dev-only dependency in the project venv (QA item 2).
- AD-13 (c10): new config MAX_INVITED_KEYS (1..100, default 10) and MODEL_CONTEXT_TOKENS (8192). Implemented in config.py.
- AD-14 (c10): inline SQL migrations in store/db.py; usage_daily has requests/tokens only, wakes/gpu_s added in step 5.
- AD-15 (c10): TLS_MODE=off allowed in test mode or on loopback LISTEN_HOST; `__main__` refuses other TLS modes until step 10.
- AD-16 (c10): input over tier limit = 413 request_too_large; output over limit = 400 invalid_request.
- AD-17 (c10): quota settle: success = actual usage; failure/rejection = full refund; client disconnect after slot grant = full reservation charged; before slot = prompt only (security fix). Implemented in api/chat.py and limits.py.

## Open Questions
(none)

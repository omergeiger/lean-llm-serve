## Last Updated
2026-11-20T22:47:19Z

## Current Phase
Build

## What We Did This Cycle
- Backend-engineer built steps 3-4: llama.cpp engine adapter, EngineHost protocol with HostController (single-flight wake, idle and max-uptime, drain, orphan reconcile), MockHost, StaticHost, RunPodHost (mock-transport tests only), /readyz, ENGINE_API_KEY_FILE. Schema `pattern`/`patternProperties` now refused (closes the ReDoS item). ruff 0.17.6 added as dev-only dependency, lint clean.
- Security-engineer reviewed the wake path: fixed a `$ref` bypass of the pattern ban (measured 16 s stall), failed-wake cooldown, host_lost status-call storm, reconcile race, token-count ordering and UTF-8 estimate, trust_env off, health body buffering. Recorded T38-T42, R17-R19 in docs/threat-model.md. T42 (P1 idle-touch and wake limits) is a mandatory step-5 item.
- QA-reviewer gated: `.venv/bin/python -m pytest -q` -> 299 passed in 0.86s; `.venv/bin/ruff check .` -> All checks passed!; compileall exit 0; secret and token-shape scans clean; mock smoke run OK and stopped; leanness 11/12. Fails: item 7 (docs/api.md and docs/operator-guide.md missing), item 8 (no FR/NFR-to-test table). Full-MVP advance to Harden: HOLD.
- Docker daemon is reachable (Server Version 29.9.3), not yet used.
- Architect not run (not a phase start). Orchestrator token-shape scan over projects and by-product docs: clean, no redactions.
- Acknowledged directives: O3, D1, D2, D3, D4, D5, D6, D7, D10

## Key Decisions
- Steps 3-4 accepted on code and tests; architecture and runtime deps unchanged (starlette, uvicorn, httpx, jsonschema).
- Schema `pattern` is refused rather than bounded: Python `re` has no timeout.
- Wake and sleep are owned by HostController; the provider adapter does one call each.

## Next Action
Cycle 12, build step 5 per build-plan.md: architect adds a short plan refresh (reference T42 in build-plan row 5); backend-engineer adds the wakes table, P1 wake limits (2 per key per day, ~2 h P1 awake allowance, admin exempt), per-key GPU-seconds, P1 idle-touch only after slot grant and within allowance, `wake_started` event with key id, and a test that a refused P1 request does not reset idle. Security-engineer reviews, qa-reviewer gates. Then step 6 (verify RunPod and llama-server field names via the human-brief or runbook check) and the meter in step 8.

## Team State
Steps 1-4 done and gated on code. No blockers, no disputes. Docker reachable, used from step 11.
Phase gates: Gate 1 (PRD) = approved v4 | Gate 2 (Design) = approved
Review ledger: PRD v4 (Approved v4) | review round 0/1 | disputes: none
ADR status: ADR-0001 serving-stack = Accepted, ADR-0002 queue-scheduling = Accepted, ADR-0003 auth = Accepted, ADR-0004 cost-control = Accepted, ADR-0005 language-stack = Accepted, ADR-0006 api-shape-streaming = Accepted, ADR-0007 tiers-retention = Accepted
Build status: steps 1-2: done | step 3 validation/limits/ReDoS: done | step 4 engine adapter and host control: done (RunPod field names unverified) | step 5 wake limits and wakes table: next | `lls engine wake/sleep/status` needs admin socket, not wired | steps 6-13: not started
Last quality gate: PASS on code/tests/lint scoped to steps 1-4 (cycle 11, 299 passed); FAIL items: docs api.md and operator-guide.md missing, no FR/NFR-to-test table (scheduled)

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
- AD-12 (c9, superseded c11): ruff added as dev-only dependency in the project venv (requirements-dev.txt, ruff==0.17.6).
- AD-13 (c10): new config MAX_INVITED_KEYS (1..100, default 10) and MODEL_CONTEXT_TOKENS (8192). Implemented in config.py.
- AD-14 (c10): inline SQL migrations in store/db.py; usage_daily has requests/tokens only, wakes/gpu_s added in step 5.
- AD-15 (c10): TLS_MODE=off allowed in test mode or on loopback LISTEN_HOST; `__main__` refuses other TLS modes until step 10.
- AD-16 (c10): input over tier limit = 413 request_too_large; output over limit = 400 invalid_request.
- AD-17 (c10): quota settle: success = actual usage; failure/rejection = full refund; client disconnect after slot grant = full reservation charged; before slot = prompt only. Implemented in api/chat.py and limits.py.
- AD-18 (c11): EngineHost methods are create/status/terminate/list_named; HostController owns wake and sleep. enginehost/base.py, lifecycle.py.
- AD-19 (c11): ENGINE_HOST=static and mock both use StaticHost; static reads its key from ENGINE_API_KEY_FILE. app.py, config.py.
- AD-20 (c11): schema `pattern`/`patternProperties` refused with unsupported_feature (scan also covers data keywords when a $ref is present); nesting over 64 refused. structured.py.
- AD-21 (c11): after a failed request-caused wake, further request-caused wakes pause for the retry-after (max 300 s); applies to P0 too, operator wake exempt. Open: should P0 be exempt? lifecycle.py.
- AD-22 (c11): insufficient_balance maps to budget_cap_reached (retry-after 3600 s); other wake failures map to model_warming (60 s); upstream 429/502/503/504 map to model_warming (30 s). lifecycle.py, llamacpp.py.
- AD-23 (c11): asleep token estimate is UTF-8 bytes/3; when upstream gives no usage, completion tokens = content chunks. llamacpp.py, chat.py.
- AD-24 (c11): /readyz is unauthenticated and exposes only the coarse engine state (asleep|waking|ready|draining). api/health.py.

## Open Questions
(none)

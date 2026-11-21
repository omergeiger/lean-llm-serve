## Last Updated
2026-11-21T04:21:10Z

## Current Phase
Build

## What We Did This Cycle
- O4 recovery: verified cycle 12's partial step 5 (wakes table, P1 wake limits 2/key/day and ~2 h allowance, admin exempt, idle-touch only after slot grant, wake_started event with key id, per-key GPU-seconds) against build-plan step 5 and tests. It passed review; nothing removed. Cycle 12's assumed decisions found in the code: AD-7 (wake counts from `wakes` only), AD-21 (failed-wake pause applies to P0), both already listed below.
- Backend-engineer finished step 5: `requests` metadata table (migration 3, no content), admin-only `/admin/usage`, `lls usage`, 4 integration tests.
- Security-engineer reviewed: fixed strict day parsing, per-key request-recording cap (20000/day) with 30-day prune, `ok` status recorded after schema validation; added recording-failure test; threat-model T43.
- QA-reviewer gated steps 1-5: `.venv/bin/python -m pytest -q` -> 318 passed in 1.08s; `.venv/bin/ruff check .` -> All checks passed!; compileall exit 0; token-shape scan clean; mock smoke run OK and stopped; leanness 11/12. Step 5 ACCEPTED. Carried fails: docs api.md and operator-guide.md missing, no FR/NFR-to-test table (step 13).
- Architect not run (not a phase start). Orchestrator token-shape scan: clean, no redactions.
- Acknowledged directives: O4, O3, D1, D2, D3, D5, D6, D7, D10

## Key Decisions
- Step 5 accepted; no new dependencies.
- Wake limits are counted from the `wakes` table only; `requests` is write-only metadata for now.
- AD-9 and AD-21 confirmed by the human (see their entries).

## Next Action
Step 6: `RunPodHost` hardening (REST via httpx MockTransport, URL from validated pod id, rate check vs ENGINE_MAX_USD_H, idempotent terminate) and verify RunPod and llama-server field names against current docs, recording them; check what steps 3-4 already cover. Then step 7 (retention incl. `requests` 30-day sweep) and step 8 (cost meter). Architect adds a short plan refresh first if step 6 scope shifts. Commit step 5 work (loop owns git).

## Team State
Steps 1-5 done and gated on code. No blockers, no disputes. Docker reachable, used from step 11.
Phase gates: Gate 1 (PRD) = approved v4 | Gate 2 (Design) = approved
Review ledger: PRD v4 (Approved v4) | review round 0/1 | disputes: none
ADR status: ADR-0001 serving-stack = Accepted, ADR-0002 queue-scheduling = Accepted, ADR-0003 auth = Accepted, ADR-0004 cost-control = Accepted, ADR-0005 language-stack = Accepted, ADR-0006 api-shape-streaming = Accepted, ADR-0007 tiers-retention = Accepted
Build status: steps 1-5: done | step 6 RunPodHost and llama adapter: partly built in step 4, field-name verification pending | `lls engine wake/sleep/status` needs admin socket, not wired | steps 7-13: not started
Last quality gate: PASS on code/tests/lint scoped to steps 1-5 (cycle 19, 318 passed); FAIL items: docs api.md and operator-guide.md missing, no FR/NFR-to-test table (scheduled step 13)

## Assumed Decisions - pending human review
- AD-1 (c9): src layout, package lean_llm_serve, setuptools build backend only.
- AD-2 (c9): exact pins in requirements.txt incl. transitive deps; hashes added at Dockerfile step.
- AD-3 (c9, amended): no async pytest plugin and no Starlette TestClient; tests use httpx.ASGITransport.
- AD-4 (c9): test-only AUTH_MODE=test, refused unless LLS_TEST_MODE=1 (c10: and loopback LISTEN_HOST).
- AD-5 (c9): streaming moved into step 1.
- AD-6 (c9): DEPLOYMENT_ID must match [a-z0-9-]{1,32} (S22).
- AD-7 (c9): wake limits counted from the wakes table only (S24); design.md section 4 usage_daily.wakes is stale, fix at Harden.
- AD-8 (c9): `lls` CLI uses argparse.
- AD-10 (c9): `x-lls-timeout-s` header can only shorten the request deadline (FR-17).
- AD-11 (c9, superseded c10): json_schema accepted, json_object refused as unsupported_feature.
- AD-12 (c9, superseded c11): ruff added as dev-only dependency (requirements-dev.txt, ruff==0.17.6).
- AD-13 (c10): config MAX_INVITED_KEYS (1..100, default 10) and MODEL_CONTEXT_TOKENS (8192).
- AD-14 (c10): inline SQL migrations in store/db.py.
- AD-15 (c10): TLS_MODE=off allowed in test mode or on loopback LISTEN_HOST; `__main__` refuses other TLS modes until step 10.
- AD-16 (c10): input over tier limit = 413 request_too_large; output over limit = 400 invalid_request.
- AD-17 (c10): quota settle: success = actual; failure = full refund; disconnect after slot grant = full reservation; before slot = prompt only.
- AD-18 (c11): EngineHost methods create/status/terminate/list_named; HostController owns wake and sleep.
- AD-19 (c11): ENGINE_HOST=static and mock both use StaticHost; static reads key from ENGINE_API_KEY_FILE.
- AD-20 (c11): schema `pattern`/`patternProperties` refused (also via $ref); nesting over 64 refused.
- AD-22 (c11): insufficient_balance maps to budget_cap_reached (retry-after 3600 s); other wake failures map to model_warming (60 s); upstream 429/502/503/504 map to model_warming (30 s).
- AD-23 (c11): asleep token estimate UTF-8 bytes/3; without upstream usage, completion tokens = content chunks.
- AD-24 (c11): /readyz unauthenticated, exposes only coarse engine state.
- AD-25 (c19): "admin" means a P0 key; no separate admin credential. api/admin.py.
- AD-26 (c19): `requests` rows hold metadata only; status ok/error/client_gone with error code separate; no row for failed-auth requests; capped at 20000 rows per key per UTC day; rows pruned after 30 days daily. wakes.py, store/db.py.
- AD-27 (c19): `/admin/usage?day=` and `lls usage --day` accept strict YYYY-MM-DD UTC only. wakes.py parse_day.
(Confirmed by human 2026-11-21: AD-9 and AD-21; they are no longer pending.)

## Open Questions
(none)

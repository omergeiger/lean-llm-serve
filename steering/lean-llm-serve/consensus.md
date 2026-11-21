## Last Updated
2026-11-21T04:32:23Z

## Current Phase
Build

## What We Did This Cycle
- Step 7 done (retention). Architect fixed stale docs (threat-model R18, v1 RunPod names; fail-closed rate wording in build-plan step 8 and design 7.1) and wrote build-plan section 7. Backend-engineer built migration 4 `content` table, fail-closed retention tier config, P0-only content write, hourly sweeper with WAL checkpoint, `lls content get/purge` (audited), 56 new tests.
- QA-reviewer gated step 7: `.venv/bin/python -m pytest -q` -> 391 passed in 1.26s; `.venv/bin/ruff check .` -> All checks passed!; token-shape scan clean; mock smoke OK and stopped; leanness 12/12; mutation checks confirm P1 non-storage canary. Step 7 ACCEPTED. Carried: api.md and operator-guide.md missing, FR/NFR-to-test table (step 13); `ruff format --check` flags 29 files (not gated).
- Security-engineer not run (no auth, API or quota change). Orchestrator token-shape scan: clean, no redactions.
- Acknowledged directives: O4, O3, D1, D2, D3, D6, D7, D10

## Key Decisions
- Step 7 accepted; no new dependencies (stdlib tomllib, sqlite3, asyncio).
- The hourly sweeper is the only deleter of retained data (replaces the daily prune in record_request).

## Next Action
Step 8 (cost meter, caps with 70/85/100% stages, budget email alerts via stdlib smtplib with mock sender, admin Unix socket, `lls engine wake/sleep/status`, `lls budget set`). Security-engineer joins (cost logic, outbound SMTP secret). Decide whether to enforce `ruff format` (default: no).

## Team State
Steps 1-7 done and gated on code. No blockers, no disputes. Docker reachable, used from step 11.
Phase gates: Gate 1 (PRD) = approved v4 | Gate 2 (Design) = approved
Review ledger: PRD v4 (Approved v4) | review round 0/1 | disputes: none
ADR status: ADR-0001 serving-stack = Accepted, ADR-0002 queue-scheduling = Accepted, ADR-0003 auth = Accepted, ADR-0004 cost-control = Accepted, ADR-0005 language-stack = Accepted, ADR-0006 api-shape-streaming = Accepted, ADR-0007 tiers-retention = Accepted
Build status: steps 1-7: done | `lls engine wake/sleep/status` and admin socket in step 8, not wired | steps 8-13: not started
Last quality gate: PASS on code/tests/lint scoped to steps 1-7 (cycle 21, 391 passed); FAIL items: docs api.md and operator-guide.md missing, no FR/NFR-to-test table (scheduled step 13)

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
- AD-28 (c20): RunPodHost targets REST API v2 (v1 retired); recorded as an implementation note on ADR-0001/0004, not a new ADR. runpod.py, build-plan section 6.
- AD-29 (c20): pod id pattern stays strict `[a-z0-9]{1,64}` (fail closed); `dataCenterIds` not passed, volume assumed to pin the data center (unverified, first-deploy check). runpod.py.
- AD-30 (c20): unknown pod rate aborts the wake and terminates the pod. lifecycle._check_rate.
- AD-31 (c20): admin socket (stdlib Unix socket DATA_DIR/admin.sock, 0600, JSON lines, audited, never TCP) is the only path for `lls engine` and `lls budget set`; built in step 8. Human to confirm.
- AD-32 (c21): P1 `content_days` fixed at 0; startup refuses any other value. config.py load_retention.
- AD-33 (c21): content stored only for successful P0 requests, findable by chatcmpl id; `lls content purge <id>` deletes content row only. wakes.py record_content, cli.py.
- AD-34 (c21): hourly sweeper (store/retention.py) is the only deleter of retained data; supersedes AD-26 daily prune.
- AD-35 (c21): `P0.content_days=0` in the tier file disables P0 content storage (range 0..90).
(Confirmed by human 2026-11-21: AD-9 and AD-21; they are no longer pending.)

## Open Questions
(none)

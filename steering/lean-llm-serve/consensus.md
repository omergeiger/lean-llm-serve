## Last Updated
2026-11-21T05:58:44Z

## Current Phase
Harden

## What We Did This Cycle
- Infra-engineer H6: cost-guardrail checklist added as RUNBOOK section 13 (AD-59).
- Security-engineer H7: threat-model.md fixes (R17, H3-2, H3-8, R39, T18, R4, T16, new section 15); proxy_headers=False set in __main__.py with tests/unit/test_main_config.py (AD-64 resolved).
- QA-reviewer gate: `.venv/bin/pytest -q` -> 521 passed, 1 deselected in 13.35s; `-m load` -> 3 passed, 519 deselected in 22.96s; ruff check clean; ruff format --check 104 files formatted; `bash tests/smoke.sh` -> smoke OK; no leftover processes. Items 1-11 PASS, leanness 12/12, ADVANCE.
- Backend Scheduler.close() test and onboarding restart note not done (3-agent cap).
- Token-shape scan: clean, no redactions.
- Acknowledged directives: O4, O3, D1, D2, D3, D6, D7, D10

## Key Decisions
- proxy_headers=False: no proxy fronts uvicorn and the throttle keys on peer address; a future proxy needs a new ADR (AD-64 final).
- Cost guardrails live in the RUNBOOK checklist, worst-case overshoot $0 over loaded credit.

## Next Action
Cycle 33: infra-engineer small RUNBOOK edits (section 13 upgrade wording vs step 2 idle-reclaim; after a cap raise no stage emails up to the highest reached stage, R38); backend-engineer Scheduler.close() unit test and onboarding.md queue_wait_timeout restart note; qa-reviewer gates. Then H9 (docs completeness, PRD coverage) and the Release-ready check by the PM.

## Team State
Harden: H1-H8 done; H9 pending, plus two small RUNBOOK edits. Gate PASS on cycle 32. No blockers, no disputes. Docker reachable.
Phase gates: Gate 1 (PRD) = approved v4 | Gate 2 (Design) = approved
Review ledger: PRD v4 (Approved v4) | review round 0/1 | disputes: none
ADR status: ADR-0001 serving-stack = Accepted, ADR-0002 queue-scheduling = Accepted, ADR-0003 auth = Accepted, ADR-0004 cost-control = Accepted, ADR-0005 language-stack = Accepted, ADR-0006 api-shape-streaming = Accepted, ADR-0007 tiers-retention = Accepted
Build status: steps 1-13: done | Harden: H1-H8 done; H9 pending
Last quality gate: PASS (cycle 32, 521 passed, 3 load passed, ruff clean, smoke OK, leanness 12/12)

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
- AD-36 (c22): `meter` stores only budget_usd, stage (high-water) and cap_state; awake seconds derived from `wakes`, not stored (design.md 4 stale). store/db.py migration 5, cost.py.
- AD-37 (c22): `lls budget set` applies to the current UTC month only; next month starts from BUDGET_MONTHLY_USD. cost.py.
- AD-38 (c22): NULL or 0 rate on a wake row is charged at ENGINE_MAX_USD_H (fail closed). cost.py.
- AD-39 (c22): at boot, stale open wakes rows are closed with reason lost, seconds up to now stay charged. wakes.py close_stale, app.py.
- AD-40 (c22): admin socket serves the service euid or root, peer uid via SO_PEERCRED/LOCAL_PEERCRED, fail closed. admin_socket.py.
- AD-41 (c22): queued requests are re-checked against the cap after slot grant and get budget_cap_reached; in-flight requests drain. api/chat.py get_slot.
- AD-42 (c22): `/readyz` gains boolean budget_warn; `/admin/usage` gains budget object. api/health.py, api/admin.py.
- AD-43 (c23): a multi-stage jump emails only the highest stage; lower stages stored with covered_by. cost.py _record_stage, alerts.py.
- AD-44 (c23): alert rows recorded even when alerts are off; boot resume sends unsent rows for the current month only; retry delay not persisted (restart retries at once, 4 attempts total). alerts.py.
- AD-45 (c23): SMTP password file read at startup only for the smtp sender; group/other-readable file refuses startup; `lls alerts test` goes through the admin socket and writes no alert row. alerts.py, admin_socket.py, cli.py.
- AD-46 (c23): ALERT_EMAIL_TO/FROM must be plain ASCII name@host. config.py.
- AD-47 (c24): TLS cert expiry not checked at load (stdlib cannot parse); control is the runbook expiry check. tlsreload.py.
- AD-48 (c24): ACME modes read TLS_CERT_FILE/TLS_KEY_FILE, missing = exit 2 in build_reloader; reload is a fixed 60 s poll (no env var); selfsigned regenerates a 30-day cert each start and is allowed on public listeners with a warning (R26). tlsreload.py, __main__.py.
- AD-49 (c25): image sets no LISTEN_HOST (loopback default); compose sets 0.0.0.0 with loopback-only publish; hashes cover cp312 manylinux x86_64/aarch64 only; no image HEALTHCHECK. deploy/Dockerfile, deploy/compose.yaml.
- AD-50 (c26): runpod host startup refuses unless ENGINE_IMAGE is repo@sha256:<64 hex> and MODEL_HF_REPO, MODEL_FILE, MODEL_SHA256 are valid. app.py.
- AD-51 (c26): cert renewal via cron one-shot certbot, no systemd timer; LLS_PUBLISH_ADDR and LLS_SECRETS_DIR are compose-only variables. deploy/targets/oci-a1-gateway.
- AD-52 (c27): smoke script at tests/smoke.sh; replay fairness asserted as the per-key cap of one running P1 request.
- AD-53 (c28): FR-33 `session_id` is validated and passed to the scheduler but not stored (SM-7 wins over the PRD wording); documented in api.md; PRD erratum is for the human (see Open Questions). Code: store/db.py, api.md.
- AD-54 (c28): revoke refusal within 30 s (cache) is stricter than the PRD 60 s; kept.
- AD-55 (c29, proposed): NFR-5 load test raises queue depths by configuration (defaults 20/10 stay). Implemented at H4.
- AD-56 (c29, proposed): for NFR-10 a client connection error on a hard crash counts as the retriable error; a normal SIGTERM shutdown gives queued requests an explicit retriable error. H5.
- AD-57 (c29, proposed): FR-4 verified with OpenAI-shaped requests via httpx only, no OpenAI client library.
- AD-58 (c29): ruff format adopted and run once; gate checks it. Files: src/, tests/, ADR-0005 note.
- AD-59 (c29, implemented c32): cost guardrails are a RUNBOOK checklist, not IaC. H6.
- AD-60 (c30): R17 two-part mitigation: output depth cap 16 (structured.py, done); H8 will refuse cyclic local $ref, $dynamicRef/$recursiveRef and more than 8 $ref per schema as unsupported_feature. Recursive schemas become unsupported.
- AD-61 (c30): `slow` pytest marker; default run skips the 20 s sustained load test, `-m load` runs it. pyproject.toml.
- AD-62 (c30): token reservations persisted at admission stay counted after SIGKILL (fail closed, bounded by in-flight requests); no boot reconcile in M1.
- AD-56 (c30, now implemented): SIGTERM fails queued requests with 503 queue_wait_timeout retry-after 30; a distinct code is optional. scheduler.py, __main__.py.
- AD-63 (c31): `$ref` that is not a JSON pointer (for example `#name` anchors) is also refused as unsupported_feature, because the cycle check cannot follow it. structured.py.
- AD-64 (c32, supersedes c31): uvicorn proxy_headers=False set; gateway terminates TLS directly, no proxy in front. __main__.py, tests/unit/test_main_config.py.
(Confirmed by human 2026-11-21: AD-9 and AD-21; they are no longer pending.)

## Open Questions
- FR-33 erratum (non-blocking): PRD says session_id is recorded in request metadata; code does not store it (SM-7). Options: (a) PRD erratum "accepted, validated, not stored in M1" (recommended); (b) store it with a migration plus security sign-off. Work continues on (a) meanwhile.

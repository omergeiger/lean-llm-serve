## Last Updated
2026-11-21T05:09:43Z

## Current Phase
Build

## What We Did This Cycle
- Step 11 finished. Infra-engineer wrote deploy/targets/oci-a1-gateway (production compose, one-shot certbot by digest, renew.sh, deploy-hook.sh, .env.example), deploy/targets/runpod-engine (wrapper Dockerfile, entrypoint.sh with sha256 check, llama.cpp flags) and deploy/RUNBOOK.md (written, never applied).
- Security-engineer: no blockers; added runpod startup validation in app.py (digest-pinned image, model repo/file/sha256 required) with a test, --proto-redir, runbook fixes; threat-model.md section 13, R32-R37, RunPod policy check recorded as a go-live blocker (T26).
- QA-reviewer: `.venv/bin/python -m pytest -q` -> 489 passed in 4.23s; `.venv/bin/ruff check .` -> All checks passed!; token scan clean; leanness 10/12. Step 11 complete, ADVANCE; engine and gateway image builds not run, live-server smoke not run.
- Architect not run. Token-shape scan: clean, no redactions.
- Acknowledged directives: O4, O3, D1, D2, D3, D6, D7, D10

## Key Decisions
- Cert renewal uses a cron-run one-shot certbot container instead of a systemd timer (leaner, no unit); ADR-0003 and build-plan need a one-line note (step 12).
- Engine wrapper image must be published to a public registry by the human; model repo/file/hash left blank in .env.example on purpose.

## Next Action
Step 12: architect first (add cron-vs-systemd note to build-plan and ADR-0003 as an implementation note, refresh plan), backend-engineer builds the replay harness for the three app shapes on the mock engine with tests, plus a runbook step for llama-bench and cold-start timing and a live-server smoke; security-engineer if public surface touched; QA gates. Then step 13 docs (api.md, operator-guide.md, onboarding.md, FR/NFR-to-test table).

## Team State
Steps 1-11 done and gated; step 11 image builds unverified (cheap gateway build to check at step 12). No blockers, no disputes. Docker reachable.
Phase gates: Gate 1 (PRD) = approved v4 | Gate 2 (Design) = approved
Review ledger: PRD v4 (Approved v4) | review round 0/1 | disputes: none
ADR status: ADR-0001 serving-stack = Accepted, ADR-0002 queue-scheduling = Accepted, ADR-0003 auth = Accepted, ADR-0004 cost-control = Accepted, ADR-0005 language-stack = Accepted, ADR-0006 api-shape-streaming = Accepted, ADR-0007 tiers-retention = Accepted
Build status: steps 1-11: done | step 12: not started | step 13: not started
Last quality gate: PASS on code/tests/lint (cycle 26, 489 passed); FAIL items: docs api.md and operator-guide.md missing, no FR/NFR-to-test table (scheduled steps 12-13)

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
(Confirmed by human 2026-11-21: AD-9 and AD-21; they are no longer pending.)

## Open Questions
(none)

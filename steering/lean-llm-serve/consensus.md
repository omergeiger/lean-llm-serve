## Last Updated
2026-11-21T11:16:25Z

## Current Phase
Define

## What We Did This Cycle
- O8 started. Product-manager wrote PRD v6 (Draft): PRD v5 plus M2 scope (memory with session_id storage, tool calls, web search, local tools, MCP, agent loops, multi-agent; agentic TextAuditAI first target). M1 and M1.5 requirements unchanged; every M2 feature off by default. New: FR-54..76, NFR-21..26, US-18..25, SM-11..15, A-14..18, OQ-18..25.
- Architect review round 1 (feasibility): R-A-21..30 in the PRD Review Log (3 High: gateway memory NFR-26, run token limit FR-64, run clock vs cold start; no ADR superseded, amendments only for ADR-0001 size and ADR-0007 notes retention).
- Security-engineer review round 1: R-S-14..27 in the Review Log (6 High: fetch SSRF, prompt-injection controls, MCP isolation, MCP supply chain, session isolation and deletion, P1 "not stored" promise vs session_id).
- The 3-sub-agent cap was reached, so the PM's one-time answers and the Gate 1 submission move to cycle 47.
- Token-shape scan clean; no redactions.
- Acknowledged directives: O6, O8, D1, D2, D3, D6, D9, D10

## Key Decisions
- Reviews are comments only; no PRD change request and no ADR superseded. Both reviewers' comments are Pending for the PM (AP1: one reply each).
- Review round 1 of 2 used (before first submission); the M2a/M2b split stays an Open Question, not a decision.

## Next Action
O8 cycle 47: product-manager answers each of R-A-21..30 and R-S-14..27 once with a one-line reason (accept and revise, or reject), revises PRD v6 accordingly, marks it `Awaiting approval`, and closes the cycle with short product Open Questions (OQ-18..25, with options and recommendation) and `## Loop Signal: block - awaiting PRD approval`. No design, no code.

## Team State
Phase gates: Gate 1 (PRD) = approved v5 (v6 not yet submitted) | Gate 2 (Design) = approved (M1 and M1.5)
Review ledger: PRD v6 (Draft) | review round 1/2 (architect and security done) | disputes: none (R-A-21..30 and R-S-14..27 pending PM reply, first raised cycle 46)
ADR status: ADR-0001..0009 = Accepted
Build status: M1 and M1.5 complete; O7 complete; M2 not started
Last quality gate: PASS (cycle 44, notice string change); no code changed since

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
- AD-65 (c34): FR-33 PRD erratum E-1 recorded (session_id not stored in M1); human to confirm or request v5. prd.md section 16.
- AD-80 (c44): E-3 FR-46 erratum added in prd.md section 16 as the governing wording; FR-46 body text left unchanged as history.
(Confirmed by human 2026-11-21: AD-9 and AD-21; they are no longer pending.)
- AD-66 (c36): M1.5 auto-retry also continues when readiness says `ready`, not only `waking`, with a fresh /readyz fetch before each retry, any other state stops it, and at most about 5 retries per send (R-S-3). design.md 15.6, ADR-0009.
- AD-67 (c36): M1.5 UI path is `/chat`; new setting `UI_ENABLED` defaults to on. ADR-0008.
- AD-68 (c36): a network error before the first text while the engine is waking is handled like `model_warming`; a stopped partial answer is sent as context in the next turn, a failed one is not. design.md 15.6.
- AD-69 (c36): FR-53 Hebrew/RTL is included via dir="auto" (low effort, low risk). ADR-0009.
- AD-70 (c36): the admin retention notice takes the configured P0 content days from the server at startup (R-S-2), not a fixed "30 days"; PRD FR-46 wording to say messages and answers are stored (R-S-1), as a clarification, not a new version.
- AD-71 (c37): U2 interpretations: item state `cut` = left out by "continue with recent turns only"; bare https URLs in markdown are linkified via parsed URL (no userinfo); emphasis uses `*`/`**` only; `[text](url)` limited to 2048 chars without spaces or `)`. ui/static/markdown.mjs, conversation.mjs.
- AD-72 (c37): Node UI tests run with the quoted glob `node --test "tests/ui/*.test.mjs"` (directory form fails on Node v25.8.1); pytest wrapper fails, not skips, if node is missing. tests/unit/test_ui_js.py.

- AD-73 (c38): a turn failing before any answer text is removed from the thread and its message returned to the input (Send is the retry); with partial text it stays marked failed with a Retry button. ui/static/app.mjs.
- AD-74 (c38): retry-after hint is clamped to 600 s in the retry time limit (security non-blocking suggestion). retry.mjs.

- AD-75 (c40): SM-10 live tests run at ENGINE_SLOTS=2 with P1_MAX_SLOTS=1 (config minimum is 2); Stop simulated by closing the connection; "admitted" = no 429 within 2 s. tests/integration/test_ui_live.py.
- AD-76 (c40): TurnGate lives in ui/static/conversation.mjs (testable in Node); per-turn id invalidated by newChat; authHeaders() throws on missing key; both forms method="post". ui/static/.

- AD-77 (c41): D-U6-1 (P0 turn stored after a dropped connection, auto-retry stores a second row) left as is; notice wording unchanged, optional human rewording. threat-model.md R43.

- AD-78 (c42): R43 admin-notice wording ("stopped or failed answers are not stored") kept; optional later rewording to "answers the service finished are stored". threat-model.md R43.
- AD-79 (c43): the slow-mock override for the Stop rehearsal lives at tests/rehearsal/compose.slow-mock.override.yaml, outside deploy/; no deploy file changed. docs/deploy-rehearsal.md.

## Open Questions
Deploy rehearsal findings (no deploy file changed; answer in one line, or leave and the recommendation stands for the deploy):
- OQ-A (low): production compose `env_file: .env` passes LLS_PUBLISH_ADDR/LLS_SECRETS_DIR, causing a harmless "unknown variable ignored" warning. Options: (a) leave, documented; (b) explicit `environment:` list in targets/oci-a1-gateway/compose.yaml; (c) add both to KNOWN_LLS_VARS in config.py. Recommend (c) at next config change, (a) until then.
- OQ-B (low): targets/oci-a1-gateway/.env.example omits WAKE_TIMEOUT_S, UI_ENABLED, P1_MAX_SLOTS. Options: (a) add as empty lines; (b) leave, runbook sentence covers it. Recommend (a).
- OQ-C (low): renew.sh runs `docker compose run` without -T under cron. Options: (a) add -T; (b) leave and check first cron log; (c) wrap with script. Recommend (a).
- OQ-D (cosmetic): runpod-engine Dockerfile header comment shows a build command that does not match the runbook. Options: (a) fix comment; (b) leave. Recommend (a).
- OQ-E (medium): threat-model T30 says keys need not be reissued after state loss, but no `lls keys import` exists. Options: (a) accept reissue for M1 and amend T30 wording (docs only); (b) add `lls keys import` (backend change); (c) back up the data volume (rejected by T13). Recommend (a).
- OQ-F (context tuning): entrypoint.sh hard-codes --parallel 4 --ctx-size 32768, so slot or context tuning needs an engine image rebuild, contradicting PRD A-13 "by configuration only". Options: (a) make slots and context come from env passed by the gateway (small deploy-file change); (b) leave and rebuild on tuning. Recommend (a) before any tuning.
- OQ-G (context tuning): after first deploy switch to Config B (4 slots x 16384) if nvidia-smi shows <= about 20,200 MiB used, else Config C (3 x 16384)? Options: yes as stated; keep current; Config D (2 x 32768). Recommend yes.

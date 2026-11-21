# Assumed decisions - review brief

Date: 2026-11-21. Scope: the assumed decisions AD-1 to AD-80 recorded during the unattended run, minus the ones the human already confirmed one by one (AD-9, AD-21, AD-31, AD-66 to AD-70). AD-1 to AD-65 were "accepted for now" as a group, so they are listed here. This brief changes no decision, no code and no deploy file. It only sorts the decisions so the human can confirm them quickly.

Groups:

- **Confirm as is:** consistent with the PRD, the accepted ADRs and the code. Nothing to do.
- **Worth a look:** sound for M1 and M1.5, but a tradeoff the human may want to tune after deploy or revisit for M2.
- **Risky:** depends on something not yet verified, or on a manual check that may not catch a failure in time. Not a defect in the code, but a real deploy could go wrong here.

Verification: lines marked "checked" were compared against the code or docs on 2026-11-21.

Security angle reviewed by architect (auth, keys, retention and cost decisions: AD-4, AD-15, AD-17, AD-22, AD-24 to AD-26, AD-29, AD-30, AD-32 to AD-48, AD-54, AD-62, AD-64), flag for security-engineer if desired.

## Confirm as is (62)

- AD-1 - src layout, setuptools only: standard and lean; confirm.
- AD-2 - exact pins incl. transitive deps, hashes in the image: supply-chain good practice; confirm.
- AD-3 - no async pytest plugin, httpx.ASGITransport: fewer dev deps; confirm.
- AD-4 - AUTH_MODE=test only with LLS_TEST_MODE=1 and loopback LISTEN_HOST: checked in config.py and app.py (both guards present); the production compose sets 0.0.0.0, so test auth is refused there; confirm.
- AD-5 - streaming built in step 1: done; confirm.
- AD-6 - DEPLOYMENT_ID pattern: keeps pod names safe; confirm.
- AD-7 - wake limits counted from the wakes table only: checked, design.md section 4 now matches the code (no wake column in usage_daily); confirm, stale-doc item closed.
- AD-8 - argparse CLI: stdlib, no dependency; confirm.
- AD-10 - timeout header can only shorten the deadline: cannot be used to hold slots longer; confirm.
- AD-11 - json_schema accepted, json_object refused (entry marked superseded): checked, api.md still refuses any type other than text or json_schema; confirm current behavior, nothing to decide.
- AD-12 - ruff as dev-only dependency (superseded entry): checked, requirements-dev.txt pins ruff==0.17.6; confirm, nothing to decide.
- AD-13 - MAX_INVITED_KEYS 1..100 default 10, MODEL_CONTEXT_TOKENS 8192: matches OQ-1 (grow to 100 by config); confirm.
- AD-14 - inline SQL migrations: no migration tool; confirm.
- AD-15 - TLS_MODE=off only in test mode or on loopback: plaintext never on a public listener; confirm.
- AD-16 - 413 for input over limit, 400 for output over limit: clear client errors; the UI's "too long" flow keys on 413; confirm.
- AD-17 - quota settle rules: checked in api/chat.py; a disconnect after the slot grant keeps the full reservation so hanging up cannot make generation free (fail closed); confirm.
- AD-18 - EngineHost methods, HostController owns wake/sleep: the portability seam the human asked for; confirm.
- AD-19 - static and mock hosts share StaticHost, key from a file: key never in env output; confirm.
- AD-22 - wake-failure error mapping: checked, provider "insufficient balance" maps to budget_cap_reached (3600 s), the meter cap uses next-month retry-after (cost.py); confirm.
- AD-24 - /readyz unauthenticated, coarse state only: needed by the UI retry check (R-S-3) and monitors; confirm (see AD-42 for the budget flag).
- AD-25 - admin = any P0 key: checked, the only admin HTTP route is read-only /admin/usage; key creation, revoke, budget and engine control are CLI or admin-socket only; confirm. Note: every reference app holds a P0 key, so a leaked app key exposes usage figures (key ids, not keys).
- AD-26 - metadata-only request rows, no row for failed auth, 20000 rows per key per day: checked; failed auth is throttled per IP in guard.py instead, and not storing it avoids writing attacker-chosen data; confirm.
- AD-27 - strict YYYY-MM-DD day parameter: confirm.
- AD-28 - RunPod REST API v2: v1 is retired; field names were checked from docs, live check at first deploy; confirm.
- AD-30 - unknown pod rate aborts the wake and terminates the pod: fail closed on cost; confirm.
- AD-32 - P1 content_days fixed at 0, startup refuses other values: checked in config.py; enforces the "never stored" promise; confirm.
- AD-33 - content stored only for successful P0 requests, purge by id: confirm.
- AD-34 - hourly sweeper is the only deleter: one code path for retention; confirm.
- AD-35 - P0 content_days=0 disables P0 content storage: gives the admin an off switch; confirm.
- AD-36 - meter stores budget, stage and cap_state only; awake seconds derived from wakes: checked, design.md section 4 now matches the code; confirm, stale-doc item closed.
- AD-37 - `lls budget set` applies to the current month only: a raise cannot silently carry over; confirm.
- AD-38 - NULL or 0 rate charged at ENGINE_MAX_USD_H: fail closed on cost; confirm.
- AD-39 - stale open wakes closed as lost at boot, seconds stay charged: conservative meter; confirm.
- AD-40 - admin socket peer-uid check (service euid or root), fail closed: confirm.
- AD-41 - queued requests re-checked against the cap after slot grant: no request slips past the cap; confirm.
- AD-43 - a multi-stage jump emails only the highest stage: avoids three emails at once; confirm.
- AD-44 - alert rows kept when alerts are off, boot resend for the current month only, 4 attempts: confirm. Minor: an unsent alert from the previous month is not resent after a restart across the month change.
- AD-45 - SMTP password file read once, refused if group/other-readable, test alert via admin socket: confirm.
- AD-46 - plain ASCII alert addresses: blocks header injection; confirm.
- AD-49 - image sets no LISTEN_HOST, compose publishes loopback only, aarch64/x86_64 hashes, no HEALTHCHECK: the Oracle A1 gateway is aarch64, covered; confirm.
- AD-50 - runpod host needs a digest-pinned image and a pinned model hash: confirm.
- AD-52 - smoke script path and fairness assertion: confirm.
- AD-53 - session_id validated, passed to the scheduler, not stored: checked (validate.py, scheduler.py, api.md); the human's FR-33 answer keeps erratum E-1; confirm.
- AD-54 - revoke takes effect within 30 s (cache) vs PRD 60 s: checked, CACHE_TTL_S = 30 in auth.py and only valid keys are cached; stricter than required; confirm.
- AD-55 - NFR-5 load test raises queue depths by config, defaults 20/10 stay: confirm (the "proposed" label is stale; it is implemented).
- AD-56 - SIGTERM fails queued requests with 503 queue_wait_timeout, retry-after 30; a hard crash counts as a connection error: confirm (listed twice in consensus; one decision).
- AD-58 - ruff format adopted: confirm.
- AD-59 - cost guardrails as a runbook checklist, not IaC: the hard stop is the prepaid RunPod credit with auto-pay off, which IaC cannot improve; confirm.
- AD-61 - slow pytest marker for the 20 s load test: confirm.
- AD-62 - token reservations stay counted after SIGKILL, no boot reconcile: checked, reserve writes to usage_daily at admission (limits.py) and test_crash_recovery.py covers it; a key can only lose quota for that day, never gain; confirm.
- AD-64 - proxy_headers off, gateway terminates TLS itself: matches guard.py using the socket peer IP; confirm.
- AD-65 - PRD erratum E-1: confirmed in effect by the human's FR-33 answer; confirm, nothing pending.
- AD-71 - U2 markdown interpretations (cut state, linkify, emphasis, link length): within the OQ-13 safe subset; confirm.
- AD-72 - Node test glob, pytest wrapper fails if node is missing: confirm.
- AD-73 - a turn failing before any text goes back to the input; partial text gets Retry: confirm.
- AD-74 - retry-after clamped to 600 s in the UI: confirm.
- AD-75 - SM-10 live tests at 2 slots, P1_MAX_SLOTS=1: a test setting, not production; confirm.
- AD-76 - TurnGate placement, per-turn id, authHeaders throws without a key, method="post" forms: confirm.
- AD-77 - D-U6-1 left as is, optional rewording: superseded by AD-78 and erratum E-3; nothing pending.
- AD-78 - R43 notice wording: resolved; checked, errors.mjs now says finished answers are stored even if the connection dropped and a retry may store a second copy; confirm.
- AD-79 - rehearsal override lives under tests/rehearsal/, outside deploy/: checked, file present; confirm.
- AD-80 - erratum E-3 governs FR-46 wording: checked in prd.md section 16; confirm.

## Worth a look (7)

- AD-20 - schema `pattern`/`patternProperties` refused: protects against regex abuse, but a reference app schema with `pattern` gets unsupported_feature; recommend keeping it, and checking the reference apps' schemas at first integration.
- AD-23 - asleep token estimate of UTF-8 bytes/3: Hebrew and other non-ASCII text count high, so long Hebrew chats hit "too long" earlier; recommend keeping for M1.5 and tuning from real usage after deploy (configuration or a small estimator change).
- AD-42 - `/readyz` budget_warn flag (unauthenticated): it tells anyone that the month is past 70% of the cap; low impact, but the UI does not use it; recommend keeping, or moving the flag to `/admin/usage` only in a later change.
- AD-48 - `selfsigned` TLS allowed on a public listener with a warning: the runbook forbids it as a steady state, but the code allows it; recommend keeping for M1, and considering a startup refusal on non-loopback without an explicit opt-in.
- AD-57 - FR-4 compatibility verified with httpx only, no OpenAI client library: the reference apps may use an OpenAI SDK that sends extra fields; recommend one call through the reference apps' real client at first deploy before trusting compatibility.
- AD-60 - recursive schemas, cyclic `$ref` and more than 8 `$ref` refused: right for M1 structured output; M2 tool schemas may need nested or recursive shapes; recommend revisiting in the M2 PRD/design.
- AD-63 - non-pointer `$ref` anchors refused: same reason and same M2 note as AD-60; recommend keeping for M1.

## Risky (3)

- AD-29 - pod id pattern strict, `dataCenterIds` not passed, volume assumed to pin the data center (unverified): if RunPod places a pod outside the volume's data center, the pod has no weights, the wake fails or times out, and those seconds are still billed; if ids contain other characters, every wake fails closed. Recommend keeping the runbook first-deploy check (RUNBOOK "AD-29, data center pinning") as a hard stop, and passing the volume's data center id if the check fails.
- AD-47 - TLS cert expiry not checked by the service; control is a manual expiry check "weekly or after any reboot": Let's Encrypt IP certificates last about 6 days, so a silent renewal failure becomes an outage before a weekly check sees it (it fails closed: no exposure, only downtime). Recommend a daily expiry check for the first weeks, and reading the renew log after the first cron runs.
- AD-51 - renewal via cron one-shot certbot, no systemd timer: lean, but cron failures are silent, and OQ-C (renew.sh calls `docker compose run` without -T under cron) may make every cron run fail. Recommend answering OQ-C (a) before the first deploy, and treating AD-47's check as the detector.

## Answers needed for any change

None of these is required: if the human says nothing, every decision stays as recorded. A change needs one of the following answers in `## Answers`:

1. OQ-C (a) "add -T to renew.sh" - a deploy-file change, lowers AD-51 risk.
2. AD-47: "check certificate expiry daily for the first N weeks" (runbook wording only), or "add an in-service expiry warning" (code change, small).
3. AD-29: "pass the data center id on pod create" if the first-deploy check fails (code change in runpod.py and one config variable).
4. AD-48: "refuse selfsigned on non-loopback without an opt-in" (code and config change).
5. AD-42: "remove budget_warn from /readyz" (code and api.md change).
6. AD-23: "tune the asleep token estimate after deploy" (later code or config change, driven by measurements).
7. AD-20, AD-57, AD-60, AD-63: no answer needed now; revisit at first integration (AD-20, AD-57) or in the M2 PRD (AD-60, AD-63).

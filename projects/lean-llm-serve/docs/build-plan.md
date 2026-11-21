# lean-llm-serve - M1 Build Plan

Status: Build complete (steps 1-13 done, Build-exit gate PASS). Harden plan in section 10. Started cycle 9 (start of Build). Owner: architect. Implements design.md (as approved at Gate 2, cycle 8) and ADR-0001..0007 (Accepted) against PRD v4. This file supersedes design.md section 11 as the order of work; design.md stays the source for behavior. Refresh at the start of Harden and Release-ready.

## 1. Rules for every step

- Tests run on a GPU-less Mac with `MockEngine`, `MockHost` and `MockSender`, no network, no weights (FR-29, D7). Fake clock injected wherever time matters (waits, idle, day/month boundaries).
- Runtime dependencies: `starlette`, `uvicorn`, `httpx`, `jsonschema` only (ADR-0005, D3), plus their transitive deps, all pinned. Dev-only: `pytest`. Anything else is stdlib (`sqlite3`, `smtplib`, `ssl`, `tomllib`, `argparse`, `hashlib`, `secrets`, `asyncio`, `logging`). A new dependency needs an ADR line first.
- Project venv only: `projects/lean-llm-serve/.venv` on Python 3.12 (pre-approved D10). No global installs.
- No secrets in the repo (D6): `.env.example` holds placeholders only; file secrets (`*_FILE`) for the RunPod key and SMTP password.
- Every step ends with the qa-reviewer's quality gate (`loop-plugin:quality-gate`) and, where marked, a security-engineer review.
- M2 fields are recognized and rejected with `unsupported_feature`; no M2 code (D9).

## 2. Module layout

```
projects/lean-llm-serve/
  pyproject.toml            # metadata, Python >=3.12,<3.13, console script `lls`, pytest config
  requirements.txt          # runtime, exact pins incl. transitive (hashes added in step 11 for the image)
  requirements-dev.txt      # -r requirements.txt + pytest
  .env.example              # every env var, placeholders only, grouped by section
  src/lean_llm_serve/
    __init__.py
    __main__.py             # `python -m lean_llm_serve` -> uvicorn with guard settings
    config.py               # env (+ optional TOML tier table) -> frozen Settings; validation; test-mode guards
    errors.py               # error codes (FR-8), OpenAI error shape, retry-after
    app.py                  # Starlette app factory: wires settings, store, engine, host, scheduler
    api/
      chat.py               # POST /v1/chat/completions (JSON and SSE)
      models.py             # GET /v1/models
      health.py             # /healthz, /readyz
      admin.py              # /admin/usage (P0 only)
    guard.py                # body cap, per-IP failed-auth throttle
    auth.py                 # Identity, key hashing, lookup + 30 s cache
    validate.py             # request schema, reserved M2 fields, metadata charset, n, max_tokens
    limits.py               # FR-7 token limits, req/min, tokens/day reserve+settle, P1 wake limits
    scheduler.py            # two-level queue, slots, P0 reserved slot, P1 fairness, waits, cancel
    engine/
      base.py               # Engine protocol: chat, chat_stream, tokenize, health
      mock.py               # MockEngine (scripted text, per-token delay, failure injection)
      llamacpp.py           # LlamaCppEngine (httpx, always streams upstream, strict parsing)
    enginehost/
      base.py               # EngineHost protocol: wake, sleep, status, list_orphans
      mock.py               # MockHost (fake clock, scripted delays/failures)
      static.py             # StaticHost (always-on ENGINE_URL)
      runpod.py             # RunPodHost (RunPod REST API v2 via httpx)
      lifecycle.py          # single-flight wake, idle watcher, max uptime, reconcile
    structured.py           # jsonschema validation of final output
    store/
      db.py                 # SQLite connection, WAL, secure_delete, migrations by user_version
      migrations/0001_init.sql ...
      retention.py          # hourly sweeper
    usage.py                # per-request metadata/content writes, usage_daily, awake_daily
    cost.py                 # meter, stage function, cap state
    alerts/
      base.py               # Sender protocol, stage-record logic, retry task
      smtp.py               # SmtpSender (stdlib smtplib)
      mock.py               # MockSender
    tlsreload.py            # reload cert/key into live SSLContext on mtime change
    clock.py                # Clock protocol + real and fake clocks
    logs.py                 # allow-listed structured log fields
    cli.py                  # `lls` (argparse): keys, content, usage, budget, engine, alerts
  tests/
    conftest.py             # settings factory (LLS_TEST_MODE=1), fake clock, app client
    unit/                   # test_config.py, test_scheduler.py, test_limits.py, test_cost.py, ...
    integration/            # test_chat_api.py, test_streaming.py, test_openai_client.py, ...
    load/                   # NFR-1, NFR-2, NFR-5 runs against MockEngine (marked, run by qa)
    replay/                 # three reference app shapes (step 12)
  deploy/
    Dockerfile              # gateway image (multi-arch)
    compose.yaml            # provider-neutral
    targets/oci-a1-gateway/  targets/runpod-engine/
    RUNBOOK.md              # human-run, never executed by agents
```

Module names follow design.md section 2; small splits (`errors`, `validate`, `usage`, `clock`, `logs`) are packaging only, no new behavior.

## 3. Ordered steps

| # | Step | Owner (review) | PRD / threats | Done when | Cycle |
|---|---|---|---|---|---|
| 1 | **Skeleton and streaming path.** `pyproject.toml`, pinned `requirements*.txt`, `.env.example` (all vars from design 3, 5, 7, 9, placeholders), `config` from env with validation and test-mode guards (`ENGINE_HOST=mock`, `ALERT_SENDER=mock`, `AUTH_MODE=test` refused unless `LLS_TEST_MODE=1`; `DEPLOYMENT_ID` charset `[a-z0-9-]{1,32}` per S22), `errors` (all FR-8 codes), `clock`, `Engine` protocol + `MockEngine`, `scheduler` (slots, P0 reserved slot, P0 FIFO, P1 per-key fairness, depth/wait limits, retry-after formula, cancellation; host state treated as always ready), `POST /v1/chat/completions` (JSON and SSE with final usage chunk) and `GET /v1/models` through the scheduler, `/healthz`. Identity comes from a test-only resolver until step 2. | backend-engineer | FR-1, FR-5, FR-8, FR-13..18 (minus warming), FR-28, FR-29, FR-33 (reject gate) | Config tests (missing/invalid values, test-mode guards, DEPLOYMENT_ID); scheduler tests (P0 always first, reserved slot, P1 fairness, queue full, wait timeout, cancel frees slot) with fake clock; chat JSON + SSE tests against MockEngine; OpenAI SDK not required yet | **9** |
| 2 | **Store and auth.** `store` (WAL, `secure_delete=ON`, 0600 file, migrations), `keys` table; `auth` (SHA-256, 8-char prefix, 30 s cache, revoke within 60 s); remove the test resolver from non-test paths; `guard` (body cap, per-IP failed-auth throttle, uvicorn limits); `lls keys create/list/set/revoke/export` | backend-engineer (security) | FR-9..12, NFR-11, NFR-13, S1, S10, T1, T15 | 100-key test; key never in logs or errors; throttle tests; export holds hashes only | **10** |
| 3 | **Request validation and limits.** `validate` (schema, reserved M2 fields, `session_id`/`user` charset, `n > 1`, default `max_tokens`), `structured` (json_schema; `stream` + json_schema rejected), FR-7 token limits, req/min, tokens/day reserve and settle (persisted), quota settle on disconnect; client-compatibility test with raw `httpx` calls shaped like the OpenAI SDK's (no SDK dependency) | backend-engineer | FR-2..4, FR-6, FR-7, FR-19..21 (quotas), FR-33, S8, S9 | Tests per FR; NFR-1 overhead load test at 20 concurrent | **10** |
| 4 | **Engine host and warming.** `EngineHost` + `MockHost` + `StaticHost`, `lifecycle` (single-flight wake, ambiguous create adopt/terminate, `WAKE_TIMEOUT_S`, bounded retries, idle watcher, `HOST_MAX_UPTIME_H`, boot reconcile by exact name prefix), scheduler asleep/warming rules (P0 waits, P1 `model_warming`, wake failure, host lost mid-request), `/readyz` engine state, `lls engine wake/sleep/status` | backend-engineer (security) | FR-26, FR-27, NFR-6, S11, S16, S19, T28, T32, T33 | Warm-up tests with fake clock; duplicate-wake and orphan tests; no provider call in suite | **11** |
| 5 | **Usage and P1 wake limits.** `requests` metadata (all tiers), `usage_daily`, `awake_daily`, `wakes` audit, GPU-seconds allocation, P1 wakes/key/day and P1 awake allowance, idle-timer rule, `/admin/usage`, `lls usage`. **S24:** wake-limit enforcement counts from the `wakes` table only (single source of truth). **T42** (docs/threat-model.md): P1 reaches the idle timer only after a slot grant and within the allowance, and the wake limits run in `admit()` before `_start_wake`. | backend-engineer (security) | FR-20, FR-21, FR-23, S12, T5, T27, T37 | Tests: failed and cancelled wakes count; joiner does not; P0 and CLI exempt; allowance exhausted refuses P1 while P0 holds GPU and stops P1 idle resets | **11** |
| 6 | **Done.** `RunPodHost` (RunPod REST API v2 via httpx, v1 retired, `httpx.MockTransport` in tests), URL from validated pod id, rate check vs `ENGINE_MAX_USD_H`, idempotent terminate with retries; `LlamaCppEngine` (always streams upstream, per-wake bearer key, no redirects, size-limited strict parsing). RunPod and llama-server field names verified against current docs and recorded. | backend-engineer (security) | FR-1, FR-3, FR-5, S13, S15, S18, S19, N1, N2 | Adapter tests on mock transports only | **20** |
| 7 | **Retention** (exact scope in section 7): migration 4 (`content` table), `store/retention.py` hourly sweeper replacing the per-day prune in `WakeLedger.record_request`, P0-only content write in `api/chat.py`, tier retention table (optional TOML via `RETENTION_TIER_FILE`) with fail-closed validation, `lls content get/purge` (audited) | backend-engineer (security) | FR-24, FR-25, S7, SM-7, T13 | SM-7 canary test (P1 text in no store file, WAL or log); per-table sweep tests with `FakeClock`; content and CLI tests per section 7 | 21 |
| 8 | `cost`: `meter` table, awake time create-to-confirmed-terminate from `wakes` rows, rate from `wakes.rate_usd_h` (the pod's v2 `cost`; an unknown rate fails closed in `lifecycle._check_rate`, which aborts the wake and terminates the pod, so no serving pod has a fallback rate; only that aborted pod's create-to-terminate seconds are charged at `ENGINE_MAX_USD_H`), stage function (70/85/100) on admission, every 60 s awake, at sleep and after `budget set`; cap behavior GQ-9 A (refuse, drain, persist `cap_state`, terminate, gateway up); re-check on every wake path (S17); `lls budget show/set` with audit; UTC month. Also lands the admin socket and `lls engine wake/sleep/status` (see below) | backend-engineer | FR-22, NFR-7, NFR-8, S17, S18, T31 | Fake-clock tests across month boundary and `budget set`; admin-socket tests (0600, refused when not owner) | 21-22 |
| 9 | `alerts`: stage records (unique month+stage, same transaction), `SmtpSender`, retry task on a dedicated single-thread executor, boot resume, `lls alerts test/status`. **S22:** STARTTLS with the verifying context and failure if the server lacks STARTTLS; startup refuses a password file readable by group/other; overall per-attempt deadline. **S25:** tests assert no second 100% email after a cap raise and no own email for covered stages. **S26:** 100% email says "GPU pod termination in progress or confirmed". | backend-engineer (security) | FR-34, T35, T36, N4 | MockSender tests per threat-model test list; SMTP tested against a local stub server only | 13 |
| 10 | `tlsreload`; `__main__` TLS modes (`ip-acme`, `selfsigned`, `off` for tests) | backend-engineer | ADR-0003, S4 | Reload test with temp cert files | 13 |
| 11 | Packaging: gateway Dockerfile (multi-arch, non-root, pinned base digest, hashed requirements), `compose.yaml`, `deploy/targets/oci-a1-gateway/` (one-shot certbot container run by cron via `renew.sh`, AD-51), `deploy/targets/runpod-engine/` (pinned CUDA image, flags, hash-check start command), `deploy/RUNBOOK.md` with the runbook items in design.md 11 | infra-engineer (security) | NFR-9, S3, S4, S20, N1..N4 | Image builds locally if Docker runs (else noted); leanness scored | RUNBOOK draft may start in 10-11; rest 13-14 |
| 12 | **Replay and smoke** (detail in section 8). Replay harness under `tests/replay/` on MockEngine for the three app shapes: DebatingAgents (several personas, short multi-turn, P1 fairness), TextAuditAI (`json_schema` structured rewriting, non-streamed), EnglishUnseenTutor (several calls per session, `session_id`); RUNBOOK steps for `llama-bench` and cold-start timing; live-server smoke script (mock engine, started and stopped within the run); gateway image build check only if Docker is running | backend-engineer (infra for RUNBOOK and image) | SM-1..3, NFR-3, NFR-4, FR-4, FR-6 | Replay tests pass on the mock; smoke script exits 0 and leaves no process running; image check run or noted as skipped | 27 |
| 13 | **Docs:** `docs/api.md` (API reference), `docs/operator-guide.md` (wake, wake limits incl. **S23** residual and response: revoke key or lower `P1_AWAKE_ALLOWANCE_MIN_PER_DAY`; **S25** interpretations; cap, top-up, alerts; cert renewal), `docs/onboarding.md` for invited users (must disclose that requests are processed by a third-party GPU provider, wording "not stored by the service", warm-up behavior); FR/NFR-to-test traceability table | docs-writer (product-manager, security) | FR-32, GQ-12, all FR/NFR | Every M1 FR/NFR maps to a test or a RUNBOOK check, or is marked untested with a reason; disclosure wording checked by security | 28 |

Steps 1-13 are done (cycles 9-28) and the Build-exit gate passed. Harden work is in section 10.

**`lls engine wake/sleep/status` and the admin socket (cycle 20 status):** not built yet. Step 4 delivered the lifecycle entry points (`wake` with cause `cli`, `sleep`, `status`) but no CLI path to the running service: the CLI only opens the SQLite file, and power actions must go through the live lifecycle (single-flight lock, budget re-check, T32 "power actions are CLI-only on the admin socket"). Moved to step 8, which needs the same channel so `lls budget set` re-evaluates the stage in the running service. Shape (design.md 2 `cli`): a stdlib asyncio Unix socket at `DATA_DIR/admin.sock`, mode 0600, line-delimited JSON, a fixed command set (`engine_wake`, `engine_sleep`, `engine_status`, `budget_reload`), each written to `audit`; never exposed over TCP; no new dependency.

## 4. Step 1 detail (cycle 9)

- **`config`:** one frozen `Settings` built from `os.environ` (and an optional `.env`-style file only in tests via the fixture, never parsed by the service). Unknown `LLS_*` vars warn. Integers, enums and paths validated; errors list every bad var then exit non-zero. Only vars used by step 1 need behavior; the rest are parsed and validated so `.env.example` is complete from the start.
- **`.env.example`:** sections Service, Auth, Limits, Scheduler, Engine, Engine host, Cost, Alerts, TLS, Data. Placeholder values only, no real address or key. `MODEL_CACHE_DIR` documented per D7 (default `~/.cache/lean-llm-serve/models/`, never inside the repo).
- **`Engine` protocol:** `async chat(req, deadline) -> Completion`, `chat_stream(req, deadline) -> AsyncIterator[Delta]` ending with usage, `async tokenize(messages) -> int`, `async health() -> bool`. Cancellation via task cancel.
- **`MockEngine`:** deterministic text derived from the last user message length (no echo of content into logs), configurable `MOCK_TOKENS_PER_S` and first-token delay, injectable failures (`timeout`, `error`, `disconnect`) for tests, token count = whitespace split.
- **`scheduler`:** `async submit(job, identity, session_id)` returns a lease context; `ENGINE_SLOTS`, `P1_MAX_SLOTS`, per-key P1 in-flight 1, depth and wait limits per tier, retry-after per design 3. Slot release in `finally`, including client disconnect during SSE.
- **API:** SSE frames in the OpenAI `chat.completion.chunk` shape, `data: [DONE]` terminator, final chunk with `usage` when `stream_options.include_usage` is set (always computed). Headers `x-lls-tier`, `x-lls-queue-wait-ms`. `tools`, `tool_choice`, `role: tool` rejected with `unsupported_feature`.

## 5. Assumed decisions (O3, for consensus.md)

| # | Decision | Reason | Where |
|---|---|---|---|
| AD-1 | `src/` layout package `lean_llm_serve`, tests in `projects/lean-llm-serve/tests/`, `pyproject.toml` with setuptools backend (build-time only) | Standard, no runtime dep, matches design.md 2 | Section 2; step 1 |
| AD-2 | Exact pins in `requirements.txt` (incl. transitive), generated in the project venv; hashes added for the image in step 11 | ADR-0005 S4 "locked dependency file" with no lock tool dependency | Steps 1, 11 |
| AD-3 | No `pytest-asyncio`/`anyio` plugin; async tests via `asyncio.run` helpers and Starlette `TestClient` (uses httpx, already a dep) | Dev-only list stays `pytest` (ADR-0005) | Step 1 |
| AD-4 | Step 1 identity from a test-only resolver (`AUTH_MODE=test`, refused unless `LLS_TEST_MODE=1`); real keys in step 2 | Streaming endpoint lands first without ever shipping an unauthenticated mode | Steps 1-2 |
| AD-5 | Streaming moved from old step 10 to step 1 | Human-ordered for this cycle; MockEngine makes it cheap | Step 1 |
| AD-6 | `DEPLOYMENT_ID` validated `[a-z0-9-]{1,32}` at startup (S22) | Used in pod names and email headers | Step 1 `config` |
| AD-7 | S24: `usage_daily` keeps no separate wake counter used for enforcement; wake counts are queried from `wakes` (display in `lls usage` derived from the same rows) | One source of truth, removes drift | Step 5 |
| AD-8 | CLI uses stdlib `argparse`, entry point `lls` | No new dependency | Steps 2+ |
| AD-9 | `RunPodHost` targets RunPod REST API v2, not v1 (v1 retired 2026-11-15); ADR-0001/0004 get an implementation note, no supersession | Same provider, key and behavior; only the wire format changed | Step 6, section 6 |
| AD-10 | Admin socket and `lls engine wake/sleep/status` move from step 4 to step 8: Unix socket `DATA_DIR/admin.sock` (0600, line JSON, fixed commands, audited) | `budget set` needs the same live-process channel; design.md 2 already names a local admin socket | Step 8 |
| AD-32 | P1 `content_days` fixed at 0; config refuses any other value | The GQ-12 promise must not be a config edit away | Step 7, section 7.2 |
| AD-33 | Content stored for `ok` requests only, keyed by `requests.id`, looked up also by the client-visible `chatcmpl-` id | FR-25 lookup by the id the operator sees in client logs | Step 7, section 7.1 |
| AD-34 | The hourly sweeper is the only deletion path for retained tables; `record_request` stops pruning (supersedes the "pruned daily" part of consensus AD-26) | One place to test retention per table | Step 7, section 7.4 |
| AD-52 | Live-server smoke script lives at `tests/smoke.sh` (not `scripts/`); replay fairness is asserted as the per-key cap of one running P1 request | Keeps all test entry points under `tests/`; the cap is the observable fairness rule on the mock | Step 12, section 8 |
| AD-51 | Cert renewal: cron-run one-shot certbot container (`deploy/targets/oci-a1-gateway/renew.sh`) instead of a systemd timer; implementation note on ADR-0003, no new ADR | Leaner: no unit file, same T1 behavior | Step 11, ADR-0003 |

## 6. Step 6 notes: verified provider field names (2026-11-21)

Sources fetched 2026-11-21 (docs only, no account, no credentials): docs.runpod.io `api-reference-v2/` pages `migrate-from-v1`, `pods/create-a-pod`, `pods/get-a-pod`, `pods/list-pods`, `pods/terminate-a-pod`, and `pods/configuration/expose-ports`; llama.cpp `tools/server/README.md` (master).

**RunPod. Finding: REST v1 is retired.** The migration page says "REST API v1 is deprecated and will be retired on November 15, 2026". `RunPodHost` now speaks API v2 (base `https://api.runpod.io/v2`, Bearer key, auth unchanged). This replaces the v1 names written from memory (threat-model R18).

| Use | v2 name (verified) | Notes |
|---|---|---|
| Create | `POST /v2/pods`, scope `pods:write` | body: `name`, `image`, `cloud` (`SECURE`), `gpu: {id, count}`, `mounts.network: [{volumeId, path}]`, `ports: ["8080/http"]`, `env` (string map) |
| GPU fallback | none (single `gpu.id`) | client-side loop over `ENGINE_GPU_TYPES`; next type only on `no_capacity` |
| Status | `status`: PROVISIONING, STARTING, RUNNING, EXITED, ERROR, TERMINATED | ERROR and unknown map to "starting" (still billable, never "gone") |
| Rate | `cost` (USD/h float, in every status) | missing or non-numeric = unknown; the controller now fails closed (aborts the wake) |
| Get | `GET /v2/pods/{id}`, scope `pods:read`; 404 is `application/problem+json` | `runtime` null unless RUNNING |
| List | `GET /v2/pods` returns `{"pods": [...], "pagination": {"nextCursor", "hasNextPage"}}`; query `limit` 1-1000, `cursor`, `includeClusterPods` | no name filter, so prefix filtering is client-side; follows up to 10 pages, then errors |
| Terminate | `DELETE /v2/pods/{id}`: 204; 404 not found; 409 cluster pod | 404 treated as success (idempotent) |
| Errors | 400 rule violation or no capacity, 402 balance, 403, 422 contract, 429 + `Retry-After` | text classification kept for 400 |
| Proxy URL | `https://{POD_ID}-{PORT}.proxy.runpod.net`, 100 s limit | page does not mention v2; verify at first deploy |

Not verified (first-deploy check, human-run): the pod id character set (docs examples `7h9k2m4n6p` and `pod_abc123`; the gateway keeps strict `[a-z0-9]{1,64}` and fails closed, so a `pod_` id would be refused); whether the network volume pins the data center without `dataCenterIds` (not passed); that `cost` is the hourly rate for a one-GPU pod.

**llama-server (README, master).**

| Item | Verified |
|---|---|
| `--api-key KEY` (env `LLAMA_API_KEY`) | yes; `GET /health` is public (no key check), consistent with T8 |
| `-np/--parallel`, `-c/--ctx-size`, `-ctk/-ctv` (`q8_0` allowed), `-ngl`, `--jinja` (default on), `--host` | yes |
| `-fa/--flash-attn [on\|off\|auto]` | **changed**: takes a value, default `auto`. The pod command uses `--flash-attn on` (design 5.1 updated cycle 20; infra-engineer applies it in step 11) |
| `GET /health` | 200 `{"status":"ok"}`; 503 `{"error": {"code": 503, "message": "Loading model", ...}}` |
| `POST /tokenize` | request `content` (+ optional `add_special` false, `parse_special` true, `with_pieces`); response `tokens` int array |
| `response_format` | `{"type":"json_schema","schema":...}` documented; the OpenAI wrapper form `{"type":"json_schema","json_schema":{"schema":...}}` (what the adapter sends) also accepted |
| `usage` | `prompt_tokens`, `completion_tokens`, `total_tokens`, `prompt_tokens_details.cached_tokens` |
| `stream_options.include_usage` | **not in the README**; the adapter sends it and counts tokens itself when usage is missing (tested). Confirm at first deploy |

## 7. Step 7 detail: retention (cycle 21)

Scope is FR-24, FR-25, SM-7 and S7 only. No new dependency (stdlib `tomllib`, `sqlite3`, `asyncio`). Step 8 scope is unchanged.

**What exists today (read before starting):** `store/db.py` has migrations 1-3 (`keys`, `usage_daily`, `audit`, `wakes`, `awake_daily`, `requests` with index `requests_ts`); `secure_delete=ON` and WAL are already set in `Store.open`. `requests` holds metadata only (no prompt, output, `session_id` or `user`) and is written by `WakeLedger.record_request` (`wakes.py`), called once per authenticated request from `rec()` in `api/chat.py`. `record_request` prunes `requests` older than `REQUESTS_KEEP_DAYS = 30` once per UTC day. `config.py` already declares `RETENTION_TIER_FILE` (default empty) but nothing reads it. There is no `content` table and no content is stored anywhere.

### 7.1 Schema (migration 4, appended to `MIGRATIONS`; never edit 1-3)

```
content: request_id INTEGER PRIMARY KEY  -- = requests.id of the same request
         ts          INTEGER NOT NULL     -- wall seconds, same value as requests.ts
         key_id      TEXT NOT NULL
         response_id TEXT NOT NULL UNIQUE -- the "chatcmpl-..." id returned to the client
         messages    TEXT NOT NULL        -- request messages as JSON (exactly what was sent to the engine)
         completion  TEXT NOT NULL        -- final assistant text (JSON) or concatenated deltas (SSE)
index content_ts ON content (ts)
```

No `tier` column and no foreign key: only P0 rows can exist (the write path refuses P1, 7.3), and the sweeper deletes by `ts`, so a `requests` row swept first never leaves `content` without its own expiry. No change to `requests` (its columns already match FR-24 metadata minus `model`, which is the single served model and is not stored per row).

### 7.2 Tier retention table (`config.py`)

- `RETENTION_TIER_FILE` empty: built-in defaults `P0: content_days=30, metadata_days=30`; `P1: content_days=0, metadata_days=30`.
- Set: read with `tomllib`; shape `[tiers.P0]` / `[tiers.P1]`, each with `content_days` and `metadata_days` (integers). Exposed as a frozen `Settings.retention: dict[tier, (content_days, metadata_days)]`.
- **Fail closed (S7), each a startup error naming the field, never the file contents:** file set but missing or unreadable; invalid TOML; a tier other than P0/P1; a tier or field missing (missing `content_days` is 0 in the design's sense, and since it is missing it fails validation); a non-integer or `bool`; `content_days` outside 0..90 or `metadata_days` outside 1..90; **`P1.content_days != 0`** (the invited-user promise "not stored by the service" is a product rule, not a tunable; see AD-32).
- Fixed, not configurable: `usage_daily`, `awake_daily`, `wakes`, `audit` 400 days (design 4). `meter` and `alerts` are kept (step 8, 9 tables; the sweeper must not touch them).

### 7.3 Content write (`api/chat.py`, `wakes.py`)

- `record_request` returns the new `requests.id` (or `None` when the per-key daily row cap skipped it); remove its per-day prune (the sweeper owns deletion). `REQUESTS_KEEP_DAYS` goes; retention comes from `Settings.retention`.
- New `WakeLedger.record_content(request_id, key_id, tier, response_id, messages, completion)`: returns without writing unless `tier == "P0"` and `content_days > 0` and `request_id is not None` (the check lives here, so no caller can store P1 content by mistake). Its own statement after the metadata insert; a write failure logs `content_record_failed` (no body) and never fails the request.
- Write only for `status == "ok"`: JSON path after `rec("ok", ...)` with `comp.text`; SSE path in `finish()` when `state.final` is set. **SSE accumulation runs only for P0** (a list of delta strings, joined at the end); for P1 no text is buffered at all. `messages` is `json.dumps` of the parsed request messages. Errors, `client_gone` and cancelled streams store no content.
- Logs and error responses are unchanged: no body, `response_id` or content in any log line.

### 7.4 Sweeper (`store/retention.py`)

- `sweep(conn, retention, now_wall) -> dict[table, deleted_rows]`, one transaction, cutoffs from the injected clock's wall time (UTC):

| Table | Delete where | Cutoff |
|---|---|---|
| `requests` | `tier = ? AND ts < ?`, once per tier | `now - metadata_days[tier] * 86400` (30 d both tiers by default) |
| `content` | `ts < ?` | `now - content_days["P0"] * 86400`; `content_days == 0` deletes all rows |
| `usage_daily` | `day < ?` | UTC date of `now - 400 d` (`YYYY-MM-DD` string compare) |
| `awake_daily` | `day < ?` | same |
| `wakes` | `started_at < ? AND ended_at IS NOT NULL` | `now - 400 d` (never an open wake: the lifecycle and step 8 meter still need it) |
| `audit` | `ts < ?` | `now - 400 d` |

- Runs once at startup and then every 3600 s as a background task in `app.py` `lifespan`, next to the reaper, using `clock.sleep`; exceptions are caught and logged as `retention_sweep_failed` (counts only) and the loop continues; cancelled on shutdown. It runs in the gateway process only (the CLI never sweeps implicitly). Log line `retention_sweep` with per-table counts.
- `secure_delete=ON` (already set) zeroes deleted cells; after a sweep that deleted `content` rows run `PRAGMA wal_checkpoint(TRUNCATE)` so the purged text does not linger in the WAL (best effort; a busy checkpoint is not an error).

### 7.5 CLI (`cli.py`, against the SQLite file like `lls keys`; no admin socket)

- `lls content get <id>`: `<id>` is a decimal `requests.id` or a `chatcmpl-` id (strict pattern `chatcmpl-[0-9a-f]{24}`); prints one JSON object (`request_id`, `response_id`, `ts` ISO UTC, `key_id`, `messages`, `completion`); not found exits 1 with "not found" (no hint whether a P1 request with that id exists).
- `lls content get --since T --until T` (ISO UTC date or datetime, `--until` exclusive, range required to be at most 31 days): JSON lines, ordered by `ts`.
- `lls content purge <id>` or `lls content purge --before T`: deletes, prints the row count, then checkpoints as in 7.4.
- Both `get` and `purge` write an `audit` row (`content_get` / `content_purge`, detail = id or range and row count; never content).

### 7.6 Tests (all with `FakeClock`, `:memory:` or `tmp_path` store; no network)

- `tests/unit/test_retention.py`, **one test per table** in 7.4: insert one row just older and one just newer than the cutoff, `FakeClock.wall` advanced, run `sweep`, assert only the old row is gone and the returned count is 1. Plus: `requests` per-tier cutoff honors a TOML with different P0/P1 `metadata_days`; `content_days=0` empties `content`; an open `wakes` row older than 400 d survives; `meter`/`alerts` absence is tolerated (tables land in steps 8-9).
- Sweeper loop: starts at lifespan, runs again after `advance(3600)`, survives an exception from one run, stops on shutdown.
- `tests/unit/test_config.py`: each fail-closed case in 7.2 raises at startup; defaults when `RETENTION_TIER_FILE` is empty; `P1.content_days = 1` refused.
- Content write: P0 JSON and P0 SSE store the exact text and `response_id`; P1 JSON and SSE store nothing; error, `client_gone` and capped-row (`request_id None`) store nothing; a failing content write still returns 200.
- **SM-7 canary (`tests/integration/test_retention_canary.py`)**: file-backed store in `tmp_path`, captured logs (`caplog` at DEBUG). Send a unique canary string as P1 through JSON, SSE, a structured-output failure and a client disconnect; assert the canary bytes appear in no file under `DATA_DIR` (db, `-wal`, `-shm`) and no log record or error body. Send a P0 canary, assert it is in `content`; advance the fake clock 31 days, sweep, checkpoint, and assert the P0 canary bytes are gone from the db and WAL files and its `requests` row is gone.
- CLI: `get` by both id forms and by range; range over 31 days refused; `purge` by id and `--before`; both write audit rows; output never includes another key's rows when filtered by id.

Assumed decisions for this step: AD-32, AD-33, AD-34 (section 5).

## 8. Step 12 detail (cycle 27)

- **Replay (`tests/replay/`):** one test module per shape, scripted request sequences shaped like each app's calls (summarized from the read-only reference repos, no copied code), run in-process against MockEngine with `FakeClock`. Assert status codes, response shape (`json_schema` output parses for TextAuditAI), per-key fairness across personas, and per-session call counts. No network, no model.
- **Smoke (`tests/smoke.sh`, AD-52; run as `projects/lean-llm-serve/tests/smoke.sh` with the project `.venv`):** starts the gateway with `LLS_TEST_MODE=1`, `ENGINE_HOST=mock`, `ALERT_SENDER=mock`, `AUTH_MODE=test`, `TLS_MODE=off` on a free 127.0.0.1 port with a temp `DATA_DIR`, sends JSON and SSE chat requests with the `p0:`/`p1:` test keys, then stops the server and removes the temp dir in a `trap` so nothing is left running. Not part of `pytest`; the quality gate runs it as a separate command.
- **RUNBOOK:** human-run `llama-bench` on the pod (tokens/s for NFR-3) and cold-start timing (create to `/readyz` ready, NFR-4); results recorded by the human.
- **Image check:** `docker build` of the gateway image only if `docker info` succeeds; otherwise note it as skipped. No push, no pull of model weights.

## 9. Step 13 detail (cycle 28): docs

Owner: docs-writer. Reviews: product-manager (FR-32 coverage, wording against PRD v4), security-engineer (disclosure and retention wording, no secrets, no internal addresses). Every claim is checked against `src/` and `deploy/`, not against design.md alone: where they differ, the code wins and the docs-writer reports the gap. Docs only; no code, config or ADR changes. No real addresses, keys, IPs or account ids: placeholders like `https://<gateway-ip>/v1` and `lls_...`.

| # | File (all under `projects/lean-llm-serve/docs/`) | Must cover | Sources to check |
|---|---|---|---|
| 1 | `api.md` (API reference, FR-32) | Every endpoint: `POST /v1/chat/completions` (JSON and SSE, final usage chunk), `GET /v1/models`, `GET /healthz`, `GET /readyz` (engine state, `budget_warn`), `GET /admin/usage` (P0 only, budget object). Every accepted request field with limits and defaults (`max_tokens` defaults and FR-7 caps, `n`, `response_format` `json_schema`, `session_id`/`user` charset), reserved M2 fields rejected with `unsupported_feature`, `stream` + `json_schema` rejected. Auth header. Error shape (`error.code`, `type`, `message`, `param`, `retry_after_s`) and **all 15 codes** in `errors.ERROR_CODES` with HTTP status and OpenAI-style type: `unauthenticated`, `forbidden`, `invalid_request`, `unsupported_feature`, `request_too_large`, `not_found`, `quota_exceeded`, `rate_limit_exceeded` (message names `p1_wakes` or `p1_awake`), `queue_full`, `queue_wait_timeout`, `model_warming`, `generation_timeout`, `structured_output_failed`, `budget_cap_reached`, `internal_error`; mark the six in `RETRY_CODES` as carrying retry-after. One OpenAI-SDK-style client example (base URL + key) | `api/*.py`, `errors.py`, `validate.py`, `structured.py`, `limits.py`, `config.py` |
| 2 | `operator-guide.md` (operator guide, FR-32) | Configuration: every env var in `.env.example` grouped by area, with default and unit (FR-28), the tier retention TOML (`RETENTION_TIER_FILE`, P1 `content_days` fixed at 0, AD-32/35). Keys: `lls keys create/list/set/revoke/export` (secret shown once, revoke takes effect within 60 s). Limits and quotas. Retention and `lls content get/purge` (audited). Wake and idle: on-demand wake, `IDLE_MINUTES`, `HOST_MAX_UPTIME_H`, `lls engine wake/sleep/status` over the admin socket via SSH (AD-31). P1 wake limits: 2 wakes/key/day, P1 awake allowance, admin exempt; **S23** residual (many invited keys can still add wakes) and the response (revoke the key or lower `P1_AWAKE_ALLOWANCE_MIN_PER_DAY`); **S25** interpretations (one email per stage per month, no second 100% email after a cap raise, covered stages send no own email). Usage: `lls usage`, `/admin/usage`, GPU-seconds are allocations. Budget: stages 70/85/100, behavior at cap (GQ-9 A), `lls budget show/set` (current month only, AD-37), raising the cap = top up RunPod, then `lls budget set`; monthly top-up to $20. Alerts: `ALERT_*`/`SMTP_*`, `lls alerts test/status`. **TLS cert renewal (AD-51):** cron runs `deploy/targets/oci-a1-gateway/renew.sh` (one-shot certbot container) every 12 h and at reboot, logs via `logger -t lls-renew`; the 60 s reload poll picks up the new cert; the expiry check and what to do near expiry; no systemd timer. Link to `deploy/RUNBOOK.md` for first deploy and teardown instead of repeating it | `.env.example`, `config.py`, `cli.py`, `cost.py`, `alerts.py`, `wakes.py`, `tlsreload.py`, `deploy/RUNBOOK.md`, `deploy/targets/oci-a1-gateway/renew.sh` |
| 3 | `onboarding.md` (invited-user guide, FR-32, GQ-12) | For P1 users, plain language: how to get and use the key, base URL, one example call. **Retention promise, exact wording "not stored by the service"** for prompts and outputs (metadata such as token counts and timings is kept 30 days; say so). **Disclosure that requests are processed by a third-party GPU provider** (RunPod Secure Cloud) while the engine runs; do not claim the provider stores nothing. Warm-up behavior: first request after idle gets `model_warming` with a retry-after (cold start up to about 5 min); busy-service behavior (`queue_full`, `queue_wait_timeout`, retry-after), daily wake and awake limits (`rate_limit_exceeded` until next UTC day), quotas, `budget_cap_reached` until next month. Structured output tip (`json_schema`, non-streamed). Who to contact | PRD v4 US-10, FR-24, FR-32; `config.py` retention; `errors.py` |
| 4 | `traceability.md` (FR/NFR-to-test table) | One row per PRD v4 item FR-1..FR-34, NFR-1..NFR-13 and SM-1..SM-7: requirement id, short name, verifying test file(s) under `tests/` (unit, integration, load, replay, `tests/smoke.sh`) or a `deploy/RUNBOOK.md` section, and status (`tested`, `runbook check`, `untested: <reason>`). Items that only a live deploy can show (for example NFR-3 tokens/s, NFR-4/NFR-6 cold start, NFR-10 restart, SM-4..SM-6) map to the RUNBOOK step | `docs/prd.md`, `tests/**`, `deploy/RUNBOOK.md` |

Done when: every endpoint and error code in `src/` appears in `api.md`; every `.env.example` variable appears in `operator-guide.md`; `onboarding.md` contains the exact phrase "not stored by the service" and the third-party GPU provider disclosure, both checked by the security-engineer; every FR/NFR/SM id in PRD v4 has a row in `traceability.md`; no em dashes, no secrets, no real addresses. The qa-reviewer's gate checks the doc-to-code links (named files and commands exist).

## 10. Harden plan

Scope: harden what Build delivered against PRD v4 and ADR-0001..0007. No new features, no new runtime dependency, no M2 code, nothing applied to any cloud (D1). The rules in section 1 still apply. Each task ends with the qa-reviewer's gate; tasks that touch auth, the public surface, secrets, cost or deploy also get a security-engineer review. Cycle slots H-A, H-B, H-C each hold at most 3 sub-agents; a slot may slip to the next one without changing the order.

### 10.1 Ordered tasks

| # | Task | Owner (review) | PRD / threats | Done when | Slot |
|---|---|---|---|---|---|
| H1 | **Formatter decision (item 6): run `ruff format` once.** Run `.venv/bin/ruff format src tests` (39 files today, line length 130 from `pyproject.toml`), then the full suite and `ruff check`. Formatting only: the commit holds no other change. From then on the gate's item 2 is `ruff check .` plus `ruff format --check .` (operator-guide "Development" lists both). Architect adds a one-line implementation note to ADR-0005 (ruff is the dev-only linter and formatter, AD-12). | backend-engineer (qa) | quality gate item 2 | `ruff format --check .` reports 0 files to reformat; tests pass unchanged; first task of H-A so later tests land already formatted | H-A |
| H2 | **Untested items, unit level (task 4, part 1).** (a) **FR-18 non-preemption:** `tests/unit/test_scheduler.py`: fill all slots (3 P1 running, then P0 holding the reserved slot), queue a P0 burst; assert every running request completes with its full scripted output, none is cancelled, and queued P0 start only as slots free. (b) **FR-30 + NFR-13 repo hygiene:** new `tests/unit/test_repo_hygiene.py`: walks `projects/lean-llm-serve/` (skips `.venv`, `.git`, `__pycache__`, `.pytest_cache`, `.ruff_cache`) and fails on any weight-like file (`*.gguf`, `*.safetensors`, `*.bin` over 5 MB, any file over 5 MB), on any `.env*` other than `.env.example`, and on the gate's strict token pattern (second grep in quality-gate item 3). Build the patterns from split string pieces so the test file never matches itself. Also asserts `MODEL_CACHE_DIR`'s default in `config.py` and `.env.example` resolves outside the repo. | backend-engineer (security) | FR-18, FR-30, NFR-13 | Both tests pass and fail when a planted temp fixture (in `tmp_path`, not the repo) is pointed at; traceability rows FR-18, FR-30, NFR-13 can move to `tested` | H-A |
| H3 | **Security review and threat-model refresh (task 2).** Add a "Harden review" section to `docs/threat-model.md`: (a) review code and docs changed since the step 11 review (step 12 replay and smoke, step 13 docs, H1-H2); (b) check the **S23** wording in `operator-guide.md` (residual: many invited keys can still add wakes; response: revoke the key or lower `P1_AWAKE_ALLOWANCE_MIN_PER_DAY`) and the **S25** interpretations (one email per stage per month, none after a cap raise, covered stages send none) against `alerts` code and tests; (c) check the **GQ-12 disclosure** in `onboarding.md`, `api.md` and `README.md`: the exact phrase "not stored by the service", the statement that prompts are processed by a third-party GPU provider (RunPod Secure Cloud) while the engine runs, and no claim that the provider stores nothing; (d) decide **R17** (schema nesting): recommended fix is a depth cap of 16 on model output before `validate_output`, returning `structured_output_failed`, as a small backend change in H-B; (e) re-rate the residual list (section 5) and mark the verification plan (section 6) items done or open; T26 result record stays pending (human, pre-go-live) | security-engineer | NFR-13, GQ-12, FR-21, FR-34, S23, S25, T26, R17 | Section written; each wording issue listed with exact file and line for the docs-writer; R17 decision recorded | H-A |
| H4 | **Queue load tests (task 1).** In `tests/load/`, marker `load`, `MockEngine` in-process, no network. (a) **NFR-2 / SM-3:** `test_priority_load.py`: configure `P1_MAX_DEPTH=60`, fill the engine, queue 50 P1 from distinct keys, then send P0 requests interleaved with more P1 arrivals; record start order from the scheduler; assert 100% of P0 start before any P1 that was queued earlier and still waiting, and no request is lost (every request ends `ok` or a documented error). Repeat over 20 seeded trials. (b) **NFR-5:** `test_sustained_load.py`: `ENGINE_SLOTS=4`, depths raised so 100 requests can be queued (`P0_MAX_DEPTH`/`P1_MAX_DEPTH` sum >= 100, see AD-55), a steady arrival rate keeping >= 100 queued; duration from `LLS_LOAD_SECONDS` (default 20 so the suite stays inside NFR-12; qa runs 600 once for the 10-minute claim); asserts no error responses, 4 in flight at peak, and no memory growth (`tracemalloc` samples after warm-up; the last sample within a fixed margin, for example 5 MB, of the first, and no strictly rising trend across 5 samples). | backend-engineer (qa runs the 600 s run) | NFR-2, NFR-5, SM-3, FR-13..15 | Default suite still under 5 min; qa records the `LLS_LOAD_SECONDS=600 pytest -m load` result line | H-B |
| H5 | **Crash recovery (NFR-10, task 4, part 2).** New `tests/integration/test_crash_recovery.py`: start `python -m lean_llm_serve` as a subprocess (test mode, mock engine, mock host, file-backed temp `DATA_DIR`, free 127.0.0.1 port, slow mock tokens), put requests running and queued, `SIGKILL` it; assert clients see a transport error (retriable by any OpenAI-style client) and none sees a success it did not get; restart on the same `DATA_DIR`; assert `/readyz` answers, usage rows for every request that completed before the kill are present (counters lose at most 60 s), open `wakes` rows are closed as `lost` (AD-39), the tokens/day reserve does not leak. Also `SIGTERM`: queued requests get a retriable error with retry-after (verify the current lifespan shutdown; if they are dropped silently, fix it in `scheduler`/`app` with the smallest change and record the code chosen as AD-56). Process killed in `finally`; nothing left running. The 2-minute restart itself stays a RUNBOOK check (compose `restart: unless-stopped`); if Docker runs, infra may add a local `docker kill`-style check in H6 | backend-engineer (security for any shutdown change) | NFR-10, FR-16, FR-20 | Test passes in the default suite, under 15 s; no leftover process | H-B |
| H6 | **Cost guardrails in `deploy/` (task 3).** No IaC: RunPod prepaid credit, auto-pay and the low-balance email are account settings, and the Oracle account must stay Free Tier, so a Terraform provider or script would add a tool and a credential for nothing (D3, AP1). Instead add a **"Cost guardrails checklist"** section to `deploy/RUNBOOK.md` that consolidates, with a tick box per item and where to check it: layer 1 RunPod prepaid credit topped up to exactly $20 on the 1st, auto-pay **off**, low-balance email on, Restricted key with pod scopes only, Secure Cloud only, network volume 25 GB; Oracle Free Tier only (no PAYG upgrade; $1 budget alert); layer 2 in-service meter env values (`BUDGET_MONTHLY_USD=20`, `ENGINE_MAX_USD_H`, `COST_FIXED_MONTHLY_USD`, `IDLE_MINUTES=15`, `HOST_MAX_UPTIME_H=8`, P1 wake limits, stage thresholds 70/85/100) with their meaning; worst-case overshoot (credit plus volume, within the 10% margin); monthly reconcile of `lls budget show` against the RunPod balance; what to do at each alert stage. Check every value against `.env.example`, `config.py` and `cost.py`; the code wins. Optional only if Docker runs: a local restart check for NFR-10 on the gateway compose file | infra-engineer (security) | FR-22, NFR-7, NFR-8, NFR-10, SM-4, GQ-4, GQ-9 | Checklist present; no paid item added; leanness scored; no cloud command run | H-B |
| H7 | **Residual doc items (task 5).** (a) Apply every wording issue from H3 to `onboarding.md`, `operator-guide.md`, `api.md`, `README.md`. (b) `operator-guide.md` "Development": test, lint, format and load commands (`pytest`, `pytest -m load`, `LLS_LOAD_SECONDS`, `ruff check`, `ruff format --check`, `tests/smoke.sh`) and the NFR-12 timing note. (c) `traceability.md`: move FR-18, FR-30, NFR-2, NFR-5, NFR-10, NFR-13 to `tested` (or partial, with reason) pointing at the new files; NFR-12 becomes "gate check: qa records the suite time"; FR-4 stays "untested: no OpenAI client library" (AD-57); FR-33 gap kept until the human answers the erratum. (d) Document the R17 depth cap in `api.md` if H3 accepts it. (e) Architect: ADR-0005 note (H1), refresh `design.md` section 11 pointer to this section, confirm the stale `usage_daily.wakes` and `meter` items (AD-7, AD-36) are already fixed in design.md section 4 so the consensus note can close. | docs-writer (security for wording; architect for d-e) | FR-32, GQ-12, all traced items | Every H3 issue closed; traceability matches `tests/` | H-C |
| H8 | **R17 fix (if H3 accepts it).** Depth cap before `validate_output`, test with a 17-deep output and a recursive schema | backend-engineer (security) | FR-3, R17 | Test passes; no new dependency | H-B (with H4-H5) |
| H9 | **Harden-exit gate.** Full quality gate (items 1-11, with `ruff format --check`), the 600 s load run, smoke, PRD coverage from the updated traceability table, leanness score; security-engineer sign-off on H3 follow-ups | qa-reviewer (security) | all | PASS and ADVANCE Harden -> Release-ready | H-C |

### 10.2 Slot plan (max 3 sub-agents each)

| Slot | Sub-agents | Tasks | Why together |
|---|---|---|---|
| H-A | backend-engineer, security-engineer, qa-reviewer | H1 then H2 (backend), H3 (security), gate on H1-H2 (qa) | Formatting lands before any new test file; the security review runs on the formatted tree and feeds H7 and H8 |
| H-B | backend-engineer, infra-engineer, qa-reviewer | H4, H5, H8 (backend), H6 (infra), gate plus 600 s load run (qa) | All code and deploy work; three independent file sets (`tests/load`, `tests/integration` + small `src` changes, `deploy/RUNBOOK.md`) |
| H-C | docs-writer, security-engineer, qa-reviewer | H7, security re-review of H5/H6/H8 changes and H7 wording, H9 | Docs follow the code; the exit gate runs last. The architect's part of H7 (e) is small and may run in any slot where a sub-agent seat is free, or in H-A (it does not depend on others) |

If H-B is too large for one backend-engineer turn, H8 moves to H-C (it is independent of H4-H5) and the security re-review covers it there.

### 10.3 Assumed decisions proposed for this plan (O3; the orchestrator records them)

| # | Decision | Reason | Where |
|---|---|---|---|
| AD-55 | NFR-5 is measured with queue depths raised by configuration to hold 100 queued requests; the FR-15 defaults (P0 20, P1 10) stay unchanged | FR-15 fixes the approved defaults, NFR-5 asks for 100 queued; both are configurable, so the load test sets the depth and the PRD needs no change | H4, `tests/load/test_sustained_load.py` |
| AD-56 | NFR-10 "fail with a retriable error": on `SIGKILL` the client's transport error is the retriable failure; on `SIGTERM` queued requests get an explicit retriable error with retry-after (code chosen in H5) | A killed process cannot answer; OpenAI-style clients retry on connection errors | H5 |
| AD-57 | FR-4 stays verified by OpenAI-shaped `httpx` requests; no OpenAI client library, even dev-only | Keeps the dev list to `pytest` + `ruff`; the replay tests already pin the request and response shapes | H7 (c) |
| AD-58 | `ruff format` adopted (run once, then `--check` in the gate); no other formatter or hook | The gate item 2 says "lint and format clean"; one mechanical commit is cheaper than a standing exception | H1, ADR-0005 note |
| AD-59 | Cost guardrails are a RUNBOOK checklist, not IaC | Every layer-1 control is an account setting with no useful API; IaC would add a tool and a credential (D3) | H6 |

## 11. M1.5 build plan (web chat UI)

Starts only after the M1.5 Gate 2 accepts ADR-0008 and ADR-0009 (design.md section 15). PRD v5, FR-35 to FR-53, NFR-14 to NFR-20, SM-8 to SM-10. The section 1 rules still apply, plus: no new runtime dependency, no build step, no npm packages; Node is used only as a dev-time test runner (`node --test`, already on the Mac); the M1 suite passes with no assertion changed (FR-52). Each step ends with the qa-reviewer's gate; steps marked (security) also get a security-engineer review.

| # | Step | Owner (review) | PRD | Done when |
|---|---|---|---|---|
| U1 | **Server side.** `ui/serve.py`: allow-list routes `/chat` and `/chat/<file>`, files read at startup, fixed content types, the 15.2 header set on UI responses only, ETag/304, GET/HEAD; `UI_ENABLED` in `config` and `.env.example`; `package-data` line; `x-lls-tier` on `GET /v1/models`; placeholder `index.html` so the routes test end to end | backend-engineer (security) | FR-35, FR-46 (header), FR-52, NFR-20 | `test_ui_static.py` passes; M1 suite unchanged and green |
| U2 | **Pure JS modules and Node tests.** `sse.mjs`, `errors.mjs`, `retry.mjs`, `trim.mjs`, `markdown.mjs`, `conversation.mjs`; `tests/ui/*.test.mjs`; `tests/unit/test_ui_js.py` launcher; FR-7 message contract case in `test_limits.py` | backend-engineer (security for `markdown.mjs`) | FR-38, FR-39, FR-42, FR-43, FR-44, FR-53 | All Node tests pass through pytest; adversarial markdown inputs under 200 ms |
| U3 | **Page.** `index.html`, `app.css`, `api.mjs`, `app.mjs`, `icon.svg`: key flow, send and Enter rules, streaming render per frame, Stop, New chat, Forget key, waiting and warming status with readiness polling only while waiting, auto-retry, errors, too-long flow, tier notice, Copy, Regenerate, leave-page prompt, `dir="auto"`, live regions; `test_ui_assets.py` (size, allow-list, external URLs, forbidden APIs, secret-scan pattern) | backend-engineer (security) | FR-36 to FR-49, FR-53, NFR-15, NFR-17 to NFR-19 | Asset tests pass; total under 100 KB; quick local look with the mock engine recorded in the report |
| U4 | **Live-server tests.** `test_ui_live.py` against a real uvicorn subprocess with the mock engine: SM-10 (20 trials running, 20 queued), SM-9 store check, SM-8 local; `tests/smoke.sh` also fetches `/chat` | backend-engineer (qa) | FR-40, FR-41, SM-8 to SM-10, NFR-16 (local) | Pass in the default suite, under 30 s added; no process left running |
| U5 | **Docs and runbook.** Chat UI sections in `onboarding.md` and `operator-guide.md` (address `https://<gateway-ip>/chat`, key held in page memory, nothing kept across reloads, tier notices, cold start, errors, check the exact address, password managers on shared computers, `UI_ENABLED`, the static "30 days" note); `api.md` documents `x-lls-tier` on `GET /v1/models`; `docs/ui-manual-checklist.md`; RUNBOOK step "run the UI manual checklist at first M1.5 deploy" (human); `traceability.md` rows FR-35 to FR-53, NFR-14 to NFR-20, SM-8 to SM-10 | docs-writer, infra-engineer for the RUNBOOK line (security for wording) | FR-50, FR-51 | Every M1.5 item maps to a test or a checklist line |
| U6 | **Threat model and exit gate.** Security-engineer adds the M1.5 entries (design.md 15.7) to `threat-model.md`; qa runs the full gate, leanness score and PRD coverage | security-engineer, qa-reviewer | all M1.5 | PASS; Build -> Harden for M1.5 |

Order: U1 and U2 can run in parallel (separate files); U3 needs both; U4 needs U3; U5 can start after U3; U6 last. Interpretations to record as assumed decisions: design.md 15.6.

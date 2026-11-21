# lean-llm-serve - Design

Status: Approved at Gate 2 ("Gate 2 final": Design approved, cycle 8 version); all seven ADRs Accepted. Phase: Build; order of work in [build-plan.md](build-plan.md). Traces to PRD v4 (Approved v4). Prices checked 2026-11-20. Provider background for the human: [human-briefs/providers.md](human-briefs/providers.md) (maintained by the architect).

## 1. Summary

Split hosting (wake option W4). An always-on **gateway** on a free Oracle Cloud Always Free Ampere A1 VM runs the **service** (a small Python ASGI app) and one SQLite file: auth, tiers, the priority queue, quotas, wake limits, usage, retention, the cost meter, budget email alerts and TLS (Let's Encrypt IP-address certificate). A separate **GPU engine host**, a RunPod **Secure Cloud** RTX A5000 24 GB pod, runs llama.cpp `llama-server` (CUDA build) with Qwen3-30B-A3B-Instruct-2507 Q4_K_M. The gateway creates the pod on the first admitted request after idle, holds P0 in the queue or returns `model_warming` (FR-8) to P1 while it starts, and terminates it after `IDLE_MINUTES` idle. Weights live on a RunPod network volume. The external spend cap is a prepaid RunPod credit with auto-pay off ($20); the gateway's meter is the second layer and emails the admin at 70/85/100%. Locally on a Mac, the engine, the engine host and the email sender are mocks, so the test suite needs no GPU, no weights and no network.

```
client (OpenAI SDK) --HTTPS :443 (IP cert)--> GATEWAY (Oracle A1 free, always on)
   service: guard -> auth -> limits -> budget -> wake limits -> scheduler -> engine adapter --HTTPS (RunPod proxy, per-wake key, always streamed)--> ENGINE HOST (RunPod A5000 pod, on demand)
      |                                     \-> engine-host adapter --RunPod REST v2 (Restricted key, file secret)--> create / status / terminate pod     llama-server CUDA, 4 slots
      |                                     \-> alerts --SMTP submission 587/465 (app password, file secret)--> admin mailbox                         weights on network volume
      +-- SQLite (keys, usage, metadata, P0 content, meter, wakes, alerts, audit)
host systemd timer (12 h) -> one-shot certbot container (port 80 for seconds) -> cert files -> service reloads them
```

| ADR | Decision | Kind | Status (human ref) |
|---|---|---|---|
| [0001](adr/0001-serving-stack.md) | Hosting + engine + model + wake behavior (W4) | full | Accepted (GQ-1 A, GQ-8, GQ-10, GQ-12 A) |
| [0002](adr/0002-queue-scheduling.md) | Priority queue and scheduling, 4 slots | full | Accepted (GQ-2) |
| [0003](adr/0003-auth.md) | API keys, pre-auth protection, TLS, engine link | full | Accepted (GQ-3, GQ-12 A) |
| [0004](adr/0004-cost-control.md) | External cap, meter, behavior at cap, email alerts, wake limits | full | Accepted (GQ-4, GQ-9 A, alerts, GQ-11 A) |
| [0005](adr/0005-language-stack.md) | Language, stack and dependencies | full | Accepted (GQ-5) |
| [0006](adr/0006-api-shape-streaming.md) | OpenAI-compatible chat-completions, streaming | confirm | Accepted (GQ-6) |
| [0007](adr/0007-tiers-retention.md) | Two tiers by key, per-tier retention | confirm | Accepted (GQ-7, GQ-12 wording) |

## 2. Components

All in one Python package `lean_llm_serve` (module names indicative). Only `enginehost` adapters know any provider API; the core imports none of them.

| Module | Responsibility | PRD |
|---|---|---|
| `config` | Env vars plus an optional TOML file (stdlib `tomllib`) for the tier table and deploy profile. Validated at startup; invalid retention fails closed; `ENGINE_HOST=mock` and `ALERT_SENDER=mock` refused unless `LLS_TEST_MODE=1`. | FR-19, FR-28 |
| `api` | Starlette routes: `/v1/chat/completions`, `/v1/models`, `/healthz`, `/readyz`, `/admin/usage`. Validation, OpenAI error shape. | FR-1..8, FR-23, FR-26 |
| `guard` | Pre-auth protection: body-size cap, per-IP failed-auth throttle (in memory), header/keep-alive timeouts passed to uvicorn. | NFR-13, T1, T15 |
| `auth` | Bearer key lookup (SHA-256 hash), 30 s cache. Key -> identity, tier, quota overrides. | FR-9..12 |
| `limits` | FR-7 token limits, default `max_tokens`, `n > 1` rejected, requests/min (in memory), tokens/day (reserve then settle, persisted), P1 wake limits (section 7.3). | FR-7, FR-21 |
| `scheduler` | Two-level queue, slot pool, P0 reserved slot, P1 per-key fairness, depth/wait limits, asleep/warming handling, cancellation. Plain async `submit()`. | FR-13..18, FR-26 |
| `engine` | `Engine` interface (`chat`, `chat_stream`, `tokenize`, `health`). `LlamaCppEngine` (httpx, always streams upstream, per-wake bearer key, size-limited strict parsing, no redirects) and `MockEngine`. | FR-1, FR-3, FR-5, FR-29 |
| `enginehost` | `EngineHost` interface (`wake`, `sleep`, `status`, `list_orphans`) returning the engine URL and hourly rate. `RunPodHost` (RunPod REST API v2 via httpx; v1 is retired), `StaticHost` (always-on engine, no-op), `MockHost` (fake clock, scripted delays and failures). Single-flight wake, idle watcher, max-uptime ceiling, reconcile. | FR-26, FR-27 |
| `structured` | `jsonschema` validation of final output; failure -> `structured_output_failed`. | FR-3 |
| `store` | SQLite (WAL, `secure_delete=ON`), migrations by `PRAGMA user_version`, hourly retention sweeper. | FR-20, FR-24, FR-25 |
| `cost` | Engine-awake meter (create call to confirmed terminate), rates, budget stages (one stage function), cap state persisted. | FR-22, FR-23, NFR-8 |
| `alerts` | Budget email alerts: stage-crossing records, `Sender` interface (`SmtpSender` on stdlib `smtplib`, `MockSender`), in-process retry task. | FR-34 |
| `tlsreload` | Re-reads cert and key files into the live `ssl.SSLContext` when their mtime changes (stdlib `ssl`). | ADR-0003 |
| `cli` | `lls keys create/list/set/revoke/export`, `lls content get/purge`, `lls usage`, `lls budget show/set`, `lls engine wake/sleep/status`, `lls alerts test/status`. Runs against the same SQLite file and a local admin socket via `docker compose exec`. | FR-11, FR-23, FR-25, FR-34 |

### Request path (`POST /v1/chat/completions`)

1. Guard: body over `MAX_BODY_BYTES` -> 413; IP in failed-auth cooldown -> 429. 2. Auth -> 401/403 (a failure counts against the IP; the key is never logged or echoed). 3. Validate body; reject reserved M2 fields with `unsupported_feature`; `session_id`/`user` limited to 64 chars of `[A-Za-z0-9_-]` (FR-33). 4. Count input tokens (engine `/tokenize` when awake; otherwise chars/3 upper estimate, settled after); apply default `max_tokens` if absent; check FR-7. 5. Budget stage (ADR-0004): at the P1 cutoff P1 gets `budget_cap_reached`; at the cap everyone does. 6. Quota check and reservation (`prompt + max_tokens`). 7. P1 wake limits (section 7.3). 8. Scheduler admission; if the engine host is asleep, trigger `wake` (section 5.2). 9. Engine call with the remaining total-time budget (FR-17); client disconnect cancels it and settles the quota (FR-16). 10. Structured-output validation. 11. Settle usage and GPU-seconds, reset the idle timer (section 7.3 rule), write metadata (all tiers) and content (P0 only), respond with `x-lls-tier` and `x-lls-queue-wait-ms`.

## 3. Scheduling details (ADR-0002)

All values are env vars, set per deploy profile. Accepted profile: GPU A.

| Setting | GPU A (accepted, A5000 + 30B-A3B) | GPU B (T4 + 8B, fallback profile) | CPU D (always on) |
|---|---|---|---|
| `ENGINE_SLOTS` (= llama-server `--parallel`) | 4 | 2 | 2 |
| `P1_MAX_SLOTS` (P0 reserved slot) | 3 | 1 | 1 |
| P1 in-flight per key | 1 | 1 | 1 |
| P0 max depth / max wait | 20 / 300 s | 20 / 300 s | 20 / 300 s |
| P1 max depth / max wait | 10 / 120 s | 10 / 120 s | 10 / 120 s |
| `REQUEST_TIMEOUT_S` (client may lower) | 120 | 180 | 600 |
| Retry-after default `avg_gen_s` before data | 15 s | 40 s | 90 s |
| Warm-up retry-after default before data | 180 s | 150 s | n/a |

- **P0:** FIFO, may use all slots. **P1:** starts only when the P0 queue is empty and a P1-eligible slot is free; picks the oldest request whose key has no request running (FIFO = aging, per-key cap = fairness). Never promoted into or ahead of P0. No preemption (FR-18).
- **Retry-after (P1):** `clamp(ceil((queued_p0 + queued_p1_ahead + 1) * avg_gen_s / slots), 5, 600)` seconds.
- **Asleep and warm-up (FR-26, GQ-8):** the first admitted request while asleep calls `wake`. While waking, P1 gets `model_warming` with retry-after = expected remaining wake time (moving average of measured wakes). P0 waits in the queue (300 s covers the expected cold start); if its wait expires while still warming, it gets `model_warming`, not `queue_wait_timeout`. If `wake` fails (no GPU free, provider error), queued requests get `model_warming` with retry-after 60 s; insufficient balance maps to `budget_cap_reached`.
- **Crash (NFR-10):** the gateway queue is in memory; on restart clients see a connection error or 5xx and retry. Usage is written per request. At boot the gateway reconciles (section 5.2 step 6).
- **Engine host lost mid-request** (pod failure, external stop at $0 balance): running requests fail with `model_warming` (retriable) and the host state resets to asleep.
- **NFR-5:** the service handles at least 4 in-flight and 100 queued requests (tested with the mock at `ENGINE_SLOTS=4`).

## 4. Data model (SQLite on the gateway, `DATA_DIR/lls.db`, mode 0600)

| Table | Content | Retention |
|---|---|---|
| `keys` | id, name, tier, sha256 hash, 8-char prefix, quota overrides, created, revoked_at | until deleted |
| `requests` | id, ts, key_id, tier, status (`ok`/`error`/`client_gone`), error_code, stream, prompt/completion tokens, queue_wait_ms, duration_ms (no `session_id`, `user` or text; one model, so not stored per row) | 30 d all tiers |
| `content` | request_id (= `requests.id`), ts, key_id, response_id (`chatcmpl-` id), messages JSON, completion | P0 only, 30 d; P1 content is not stored by the service (P1 `content_days` fixed at 0) |
| `usage_daily` | key_id, day (UTC), requests, tokens, gpu_s. No wake column: wake limits and the wake counts in `lls usage` come from the `wakes` table only (S24, AD-7) | 400 d |
| `awake_daily` | day (UTC), p0_s, p1_only_s | 400 d |
| `meter` | month (UTC), budget_usd (the month's cap: `BUDGET_MONTHLY_USD` or `lls budget set`), stage (high-water, never lowered in the month), cap_state (`''`/`capped`). Awake seconds and rates are not stored: the estimate is derived from `wakes` rows (`rate_usd_h`, unknown or 0 charged at `ENGINE_MAX_USD_H`) plus `COST_FIXED_MONTHLY_USD` (AD-36, AD-38) | kept |
| `wakes` (wake audit log) | id, started_at, cause (`request`/`cli`), key_id, tier, pod_id, gpu_type, rate_usd_h, ready_at, ended_at, end_reason (`idle`/`max_uptime`/`cap`/`failed`/`timeout`/`cancelled`/`lost`) | 400 d |
| `alerts` | month, stage (70/85/100), crossed_at, estimate_usd, budget_usd, sent_at, attempts, last_error (error class only), covered_by | kept |
| `audit` | id, ts, actor (`cli`), action (`key_*`, `content_*`, `budget_set`, and the admin-socket commands `engine_wake`, `engine_sleep`, `engine_status`, `budget_reload`, `alerts_test`), detail (text or JSON, never a secret) | 400 d |

Retention comes from the tier table; missing or invalid `content_days` means 0 and fails startup validation. Logs carry allow-listed metadata fields only, never bodies or keys. No content ever reaches the engine host's disk: llama-server runs without prompt logging, and the network volume holds only weights. `wakes` replaces the earlier `engine_hosts` table. Runbook: no automatic snapshots or backups of the gateway volume (T13).

## 5. Model, engine and wake lifecycle (ADR-0001 A, accepted)

### 5.1 Model and sizing

- **Model:** Qwen3-30B-A3B-Instruct-2507, GGUF Q4_K_M, 18.6 GB, Apache 2.0, non-thinking only, 262,144 native context, tool-call trained (M2). MoE with about 3B active parameters, so it decodes like a 3B model on bandwidth. Fallback by config only: Qwen3-8B Q4_K_M (5.03 GB, Apache 2.0, run non-thinking).
- **VRAM (24 GB):** weights 18.6 GB + KV cache 4 slots x 8k tokens with `q8_0` (about 1.7 GB) + compute buffers about 1-1.5 GB = about 21.5-22 GB. Fits; verify with the real allocator at first deploy. If tight, 3 slots or 6k context per slot.
- **Engine flags:** `--parallel 4 --ctx-size 32768 --cache-type-k q8_0 --cache-type-v q8_0 --flash-attn on --jinja -ngl 99 --api-key $ENGINE_KEY --host 0.0.0.0` (flag spellings verified 2026-11-21, [build-plan.md section 6](build-plan.md); `--flash-attn` now takes a value). Prompt caching on by default. No `--verbose`, no prompt logging.
- **Weights (D7 approved, GQ-1):** on a 25 GB RunPod network volume in one Secure Cloud data center. The first wake downloads them once into the volume. Never in the repo, never on the Mac. **Integrity (S20):** `MODEL_SHA256` in config; the pod start command checks the file hash once, when no `.verified` marker matching that hash exists on the volume, and refuses to start llama-server on mismatch. Image pinned by digest (`ENGINE_IMAGE`).

### 5.2 Wake lifecycle (W4, GQ-8)

1. **Asleep:** no engine host exists; cost is the network volume only.
2. **Wake (single-flight, S11):** under one lock, re-check the budget stage (S17: every wake path, including retries and `lls engine wake`), apply P1 wake limits for request-caused wakes (section 7.3), insert the `wakes` row (state `waking`, key id) before any provider call, generate a random per-wake engine key, then `POST` create pod: pinned CUDA image digest, network volume id (pins the data center), ordered GPU list `ENGINE_GPU_TYPES` (default A5000, then 3090, A40, L4), `ENGINE_MAX_USD_H`, Secure Cloud only (Community Cloud never requested), the HTTP port, env with the key, name `lls-<DEPLOYMENT_ID>-<wake id>`. Arguments come only from config, never from a request (S19). API v2 (`POST /v2/pods`, one `gpu.id` per create, so the GPU list is tried client-side in order, moving on only on no capacity); field names verified 2026-11-21 in [build-plan.md section 6](build-plan.md).
3. **Ambiguous create (S11):** after any create error or timeout, list pods by the exact name; adopt the one found or terminate extras, then retry with backoff, at most `WAKE_MAX_ATTEMPTS=3` per episode, and never when no request is waiting.
4. **Ready:** poll `status`, then `GET /health` on the engine URL until loaded. The URL is built from the validated pod id (`[a-z0-9]+`) and a fixed proxy pattern, never from a free URL field (S15). If the actual rate exceeds `ENGINE_MAX_USD_H`, terminate at once (S18). If not ready after `WAKE_TIMEOUT_S=480`, terminate (`end_reason=timeout`). Then dispatch queued work (P0 first).
5. **Sleep:** after `IDLE_MINUTES=15` without a qualifying idle-timer reset (section 7.3), or `HOST_MAX_UPTIME_H=8` awake, or at the cap: drain running requests (up to `REQUEST_TIMEOUT_S`), then terminate; terminate is idempotent and retried with backoff until `status` confirms (S17). Terminate, not stop: a stopped pod can resume with no GPU free, and terminate leaves no container-disk charge.
6. **Reconcile (S16, S19):** at boot and after create errors, list pods and terminate any named `lls-<DEPLOYMENT_ID>-*` that the gateway does not track (a restart loses the per-wake key, so a warm pod is reaped by design). Pods without that exact prefix are never touched.

**Cold start estimate:** pod placement 10-60 s + image pull 30-90 s + model load 18.6 GB at 200-400 MB/s = about **1.5-4 min**; NFR-6 limit **5 min**. The meter counts from the create call to confirmed terminate (S18).

**Gateway sizing:** A1 Flex 1 OCPU / 2 GB (inside the 2 OCPU / 12 GB Always Free allowance). Small memory keeps memory use above Oracle's 20% idle threshold (check instance metrics after week one). If reclaim still happens: upgrade to Pay As You Go (Always Free stays unbilled) with a $1 budget alert, or move the gateway (one deploy-target folder).

**CPU fallback while the GPU wakes:** not in M1 (GQ-10). The seam stays: a composite `Engine` could route to a fallback later if the PRD allows it.

### 5.3 Engine comparison (unchanged choice)

| Engine | Structured output | Streaming | GPU + CPU | Notes |
|---|---|---|---|---|
| **llama.cpp server** (accepted) | json_schema via grammar | SSE | both, one API | Single binary; fixed slots match our scheduler |
| Ollama | json_schema | yes | both | Adds a model manager; no gain |
| vLLM | xgrammar | yes | GPU | Larger image, slower cold start; no need at 4 slots |

## 6. Hosting options and cost (ADR-0001, option A accepted)

Plain-language provider brief (Oracle Cloud and RunPod, open items resolved): [human-briefs/providers.md](human-briefs/providers.md). Typical month assumes 45 GPU-awake hours. tok/s are estimates; the runbook measures them with `llama-bench` at first deploy. Prices checked 2026-11-20. Options B-D are kept as the record and as fallbacks behind `EngineHost`.

| Option | Idle / typical / $20 buys | Hourly | Est. generate tok/s (warm) | Leanness /12 |
|---|---|---|---|---|
| **A (accepted): Oracle free gateway + RunPod Secure A5000 24 GB, Qwen3-30B-A3B** | $1.75 / $13.90 / about 67 h | $0.27 | 80-120 | 9 |
| B: Oracle free gateway + AWS g4dn.xlarge Spot (T4 16 GB), Qwen3-8B | $2.40 / $12.75 / about 76 h | $0.225 + $0.005 IPv4 | 20-40 | 8 |
| C: GCP e2-micro free gateway + g2-standard-4 Spot (L4 24 GB), Qwen3-30B-A3B | $5.00 (+ $3.65 if the gateway IP is billed) / $24.15 / about 35 h | $0.423 + $0.0025 IP | 40-75 | 8 |
| D: Always-on CPU fixed-price VPS, 12 vCPU / 48 GB, Qwen3-30B-A3B | about $22-28 fixed | n/a | 8-15 | 11 |

Fixed parts: A 25 GB network volume x $0.07; B 30 GB gp3 x $0.08; C 50 GB pd-balanced x $0.10. D is Contabo Cloud VPS 12 class (figures conflicting on 2026-11-20).

### Estimated time per reference use case (warm; add the cold start, 1.5-4 min, to the first request after idle)

| Option | Moderator | Speaker turn (first token / full 1,500) | TextAuditAI 800 / 1,500 out | Tutor step |
|---|---|---|---|---|
| A | 1.5-2.5 s | under 1 s / 13-19 s | 8-11 s / 14-20 s | 5-8 s |
| B | 4-8 s | about 1 s / 38-75 s | 22-42 s / 40-77 s (can miss 60 s) | 15-30 s |
| C | 2-4 s | under 1 s / 20-38 s | 12-21 s / 21-39 s | 8-15 s |
| D | 13-25 s | 3-6 s / 100-190 s | 70-130 s / 120-220 s | 40-75 s |
| PRD target | 10 s (NFR-4) | 2 s TTFT (NFR-4) | 60 s at 1,500 out (NFR-3) | 10-30 s (PRD 3.3) |

- **A** meets NFR-3 and NFR-4 warm with margin (estimate; PRD v4 A-10). **What $50 buys on top:** about 175 A5000 hours/month (warm through a working day with `IDLE_MINUTES=60`), or an A40 48 GB ($0.59/h) for a larger model.

## 7. Cost control (ADR-0004, accepted)

### 7.1 Cap and meter

- **External cap (layer 1, GQ-4):** RunPod prepaid credit, auto-pay **off**, topped up by hand on the 1st of each month to a balance of exactly $20 (never more: the balance is the real cap); low-balance email on. RunPod stops all pods at $0. Oracle account kept Free Tier only.
- **In-service meter (layer 2):** `estimate = fixed_usd + engine_awake_hours * rate_usd_h`; awake time from the create call to confirmed terminate; rate from the provider response (v2 pod field `cost`, USD/h); a pod whose rate is missing, non-numeric or above `ENGINE_MAX_USD_H` never serves: the lifecycle aborts the wake and terminates the pod (fail closed, S18, `lifecycle._check_rate`). `ENGINE_MAX_USD_H` is therefore never a stand-in rate for a serving pod; the meter uses it only to charge the create-to-terminate seconds of such an aborted pod (the conservative upper bound). Month boundary: UTC calendar month (host clock via NTP). Stages from `BUDGET_WARN_PCT=70`, `BUDGET_P1_CUTOFF_PCT=85`, `BUDGET_CAP_PCT=100` of `BUDGET_MONTHLY_USD=20`, evaluated by one stage function on every admission, every 60 s while awake, at sleep and after `lls budget set`.
- **Warn (70%):** `budget_warn` in `/readyz`, figures in the P0 report, email. **P1 cutoff (85%):** P1 refused with `budget_cap_reached`, P0 continues, email. **Cap (100%, GQ-9 A):** refuse all new generation (P0 and P1) with `budget_cap_reached` and retry-after at the start of next month (UTC); running requests finish within `REQUEST_TIMEOUT_S`; persist `cap_state`; terminate the pod; the free gateway stays up and keeps answering with the error; email. No admin wake override at the cap (S17): raise the cap instead.
- **Raising the cap mid-month:** top up RunPod, then `lls budget set <usd>` (stored in SQLite, audit row, no redeploy); stages are re-evaluated and `cap_state` clears if below 100%.

| Setting (profile A) | Value |
|---|---|
| `BUDGET_MONTHLY_USD` | 20 |
| `COST_FIXED_MONTHLY_USD` / `ENGINE_MAX_USD_H` | 1.75 / 0.59 (serving rate always from the provider; unknown rate = wake aborted) |
| Idle-cost target (NFR-7) / cold-start limit (NFR-6) | $2 / 5 min |
| `IDLE_MINUTES` / `HOST_MAX_UPTIME_H` / `WAKE_TIMEOUT_S` | 15 / 8 / 480 |
| Worst-case overshoot | $0 over the loaded credit |

### 7.2 Budget email alerts (FR-34)

**Delivery choice:** Python's standard `smtplib` + `email.message` + `ssl`, sending through SMTP submission (port 587 STARTTLS, or 465 implicit TLS) of an existing mailbox with an app password, or any provider's free SMTP relay with the same settings. No new runtime dependency, no paid item, no new process: sending runs in a worker thread (`asyncio.to_thread`) from a short-lived asyncio task inside the service. Port 25 is never used (often blocked on cloud VMs). Alternatives rejected: an email API over HTTPS (needs a provider account and a per-provider adapter; same secret count); a local MTA (a new long-running process, breaks NFR-9); RunPod's low-balance email alone (tracks the balance, not the stages).

| Env var (in `.env.example`, placeholders only) | Default | Meaning |
|---|---|---|
| `ALERT_EMAIL_TO` | empty | Recipient(s), comma-separated. **Empty = alerts off.** |
| `ALERT_EMAIL_FROM` | empty | Sender address (usually the mailbox's own address) |
| `ALERT_SENDER` | `smtp` | `smtp` or `mock` (`mock` only with `LLS_TEST_MODE=1`; tests use it) |
| `SMTP_HOST` / `SMTP_PORT` | empty / 587 | Submission server |
| `SMTP_SECURITY` | `starttls` | `starttls` or `ssl`; plaintext is refused |
| `SMTP_USER` | empty | Login, usually the sender address |
| `SMTP_PASSWORD_FILE` | empty | Path to a 0400 file holding the app password (file secret, like the provider key) |
| `SMTP_TIMEOUT_S` | 20 | Per-attempt connect/send timeout |
| `ALERT_RETRY_DELAYS_S` | `60,300,1800` | Delays between attempts (4 attempts total) |

- **Once per stage per month, persisted:** when the stage function sees a stage above the highest recorded for the current UTC month, it does `INSERT OR IGNORE` into `alerts` (unique month + stage) in the same transaction that records the stage, then schedules the send. If several stages are crossed at once (for example a large `lls budget set` decrease), one email names the highest stage and lower stages are recorded with `covered_by`, so no stage ever repeats. Lowering the estimate (raising the cap) never re-arms a stage within the month.
- **Content (no prompts, keys or key ids):** subject `[lean-llm-serve] Budget <stage>% reached (<YYYY-MM>)`; body: stage and what is happening now (warn: nothing blocked; 85%: invited users refused, admin continues; 100%: all generation refused, GPU pod terminated, gateway up); month-to-date estimate and cap in USD with the percentage; next stage and its dollar value; how to raise the cap (top up RunPod, then `lls budget set <usd>`); when it resets (1st of next month UTC, top up to $20); deployment id.
- **Retry and failure isolation:** up to 4 attempts with `ALERT_RETRY_DELAYS_S`; each failure logs `alert_send_failed` with stage and error class only (never the password or server reply bodies); after the last attempt `alert_gave_up` is logged and shown by `lls alerts status` and in `/admin/usage`. At boot, unsent rows of the current month with attempts left resume. Exceptions are caught inside the task; the request path and the cap logic never await the send, so a slow or failed email cannot delay, fail or change any request or the cap.
- **Config errors:** `ALERT_EMAIL_TO` set but SMTP settings missing -> a startup warning, alerts reported `misconfigured` in `/admin/usage`; the service still starts. Runbook step: `lls alerts test` sends a test email at deploy.
- **Security notes (for the security-engineer):** new outbound connection gateway -> `SMTP_HOST:587/465` with TLS verification on (default `ssl` context, no fallback to plaintext); new secret: the mailbox app password, as a 0400 file secret, never in env dumps, logs or the repo; header injection prevented by rejecting CR/LF in configured addresses at startup; recommended: a dedicated or low-value mailbox, so a gateway compromise exposes only the ability to send from it. Oracle security list egress must allow the port (default egress rule allows all).

### 7.3 P1 wake limits (FR-21, GQ-11 A)

| Env var | Default | Meaning |
|---|---|---|
| `P1_WAKES_PER_KEY_PER_DAY` | 2 | Wakes each P1 key may trigger per UTC day |
| `P1_AWAKE_ALLOWANCE_MIN_PER_DAY` | 120 | P1-only engine-awake minutes per UTC day, all P1 keys together |
| `IDLE_MINUTES`, `HOST_MAX_UPTIME_H`, `BUDGET_*_PCT` | 15, 8, 70/85/100 | As in 7.1 |

- **Counting wakes:** a wake is charged to the key whose admitted request found the engine asleep and triggered it, at the moment its `wakes` row is inserted (inside the single-flight lock), so failed, timed-out and cancelled wakes count. Requests that join an engine that is waking or ready never count. Retries inside one wake episode count once. Count = `wakes` rows today for that key with `tier=P1`.
- **Allowance accounting:** each awake second (create to confirmed terminate) is P0 if a P0 request is queued or running, or `now < p0_hold_until` (last P0 admission or P0/CLI wake + `IDLE_MINUTES`); otherwise it is P1-only. The meter ticks every 10 s and flushes `awake_daily` every 60 s and at sleep.
- **Enforcement (step 7 of the request path):** P1 only. If `p1_only_s` today >= allowance: `rate_limit_exceeded`, retry-after = next UTC midnight, including queued P1 requests; running P1 requests finish but no longer reset the idle timer. Else if the engine is asleep and the key has used its wakes today: `rate_limit_exceeded`, retry-after next UTC midnight. The error message names which limit (`p1_wakes` or `p1_awake`).
- **Idle-timer rule:** reset only by authenticated, admitted generation requests (T5): P0 always; P1 only while the P1 awake allowance has time left. Probes, rejected and unauthenticated requests never reset it.
- **Admin exempt:** P0 keys and `lls engine wake` have no wake or awake limits; only the monthly cap and `HOST_MAX_UPTIME_H` apply.
- **Audit and attribution:** every wake writes a `wakes` row and an allow-listed `wake` log line (wake id, cause, key id, tier, outcome). GPU-seconds per key in `usage_daily.gpu_s` = the key's generation time + the create-to-ready time of wakes it triggered (an allocation; parallel slots share the GPU). Shown in `/admin/usage` and `lls usage`.

## 8. Security controls

S1-S10 as accepted in cycle 5; S11-S21 answered in section 14.

| ID | Control in the design | Where |
|---|---|---|
| S1 | `MAX_BODY_BYTES=1048576`; per-IP failed-auth throttle (10 failures/min -> 429 for 5 min); uvicorn `timeout_keep_alive=5`, `limit_concurrency=64`; key never logged | `guard`, ADR-0003 |
| S2 | Engine-awake meter; idle reset by authenticated admitted requests only; `HOST_MAX_UPTIME_H`; prepaid balance bounds a gateway failure | 7.1, ADR-0004 |
| S3 | Gateway: firewall and iptables allow 443, and 80 for ACME; non-root; no Docker socket. Engine: only the provider's HTTPS proxy port; every request needs the per-wake key | ADR-0001, ADR-0003 |
| S4 | certbot, engine and base images pinned by digest; TLS key 0600; expired or missing cert fails closed | ADR-0003 |
| S5 | One admin key per reference app | runbook |
| S6 | `/readyz`: `ready`/`not_ready`, `engine: asleep/waking/ready`, `budget_warn`; figures only in the P0 report | ADR-0004 |
| S7 | Retention fails closed; `PRAGMA secure_delete=ON` | `store` |
| S8 | Metadata fields length/charset limited; validation errors log code and field only | `api` |
| S9 | Default `max_tokens` = tier cap; `n > 1` rejected; quota settled on disconnect | `limits` |
| S10 | Rejected (key expiry not in M1); revoke covers it | ADR-0003 |
| N1 | Provider key: RunPod Restricted, Pods scope only, 0400 file secret `RUNPOD_API_KEY_FILE`, never logged; bounded by the prepaid balance | ADR-0003 |
| N2 | Per-wake engine key: random, gateway memory only, passed at creation, discarded at terminate | `enginehost` |
| N3 | Engine traffic is TLS to the RunPod proxy, which terminates TLS; proxy and GPU host see prompts while processing (accepted, GQ-12 A); no content written on the engine host | ADR-0003 |
| N4 | SMTP app password as 0400 file secret; TLS to the SMTP server verified; no content in emails | 7.2 |

## 9. Portability (Gate 2 design requirement)

| Seam | Mechanism | Moving providers means |
|---|---|---|
| Engine and model | `Engine` interface; `MODEL_NAME`, `MODEL_HF_REPO`, `MODEL_FILE`, `MODEL_SHA256`, `ENGINE_SLOTS`, `ENGINE_IMAGE` | Change env; another engine = one adapter class |
| Engine host power | `EngineHost` interface; `ENGINE_HOST=runpod\|static\|mock` (+ `aws-ec2`, `gcp-gce` later) | One adapter class (about 100 lines) per provider |
| Deploy target and packaging | Provider-neutral `deploy/compose.yaml`; `deploy/targets/<name>/` | Add one target folder |
| Cost-meter rates | `BUDGET_MONTHLY_USD`, `COST_FIXED_MONTHLY_USD`, `ENGINE_MAX_USD_H` | Set the new rates |
| TLS and hostname | `TLS_MODE=ip-acme\|hostname-acme\|selfsigned\|off`, `TLS_HOSTNAME`, `TLS_CERT_FILE`, `TLS_KEY_FILE` | Change mode |
| Email delivery | `Sender` interface, SMTP settings by env | Change SMTP host and credentials |
| Always-on single host | `ENGINE_HOST=static` with `ENGINE_URL` | Same code runs option D or any always-on GPU |

## 10. PRD alignment (PRD v4, Approved v4)

- **No PRD change request.** PRD v4 contains the earlier v3 changes plus the four round-2 changes (GQ-9, FR-34, GQ-11 in FR-21, GQ-12 wording). This design implements them as written. CR-1 and CR-2 are closed.
- **Interpretations (no PRD change):** spend is driven by engine-awake time, so per-key cost and GPU-seconds are allocations (FR-22, FR-23, FR-21). `stream: true` with `response_format: json_schema` is rejected with `unsupported_feature` (FR-3, FR-5). After the P1 awake allowance is used, P1 is refused even while P0 keeps the GPU awake (FR-21 literal). A TextAuditAI call that hits a sleeping engine fails its own 60 s give-up once; `lls engine wake` before a session avoids it.

## 11. Build plan

Superseded as the order of work by [build-plan.md](build-plan.md) (cycle 9; as of cycle 28 steps 1-12 are done and the docs step is detailed in build-plan.md section 9); the table below is kept as the Gate 2 record, and the runbook items remain the infra-engineer's input. Order of work after Gate 2 ("Design approved"). Each step lands with tests that run on the Mac with the mock engine, mock engine host and mock sender.

| # | Step | Owner | Done when |
|---|---|---|---|
| 1 | Skeleton, `config` (profiles, test-mode guards), `.env.example` (all vars in sections 3, 5, 7, 9), error shape, `/healthz` `/readyz`, `MockEngine`, `MockHost`, `MockSender` | backend-engineer | Config validation tests pass |
| 2 | `store` with migrations and `secure_delete`; `auth`; `guard`; `lls keys` CLI incl. `export` (hashes, names, tiers only) | backend-engineer, security review | FR-9..12, S1 tests, 100 keys |
| 3 | Chat completions and models through the adapter (always-stream upstream, strict size-limited parsing); FR-7 limits, default `max_tokens`, `n`; reserved M2 fields; metadata charset; structured output | backend-engineer | FR-1..4, FR-6..8, FR-33, S8, S9 tests; OpenAI SDK client test |
| 4 | `scheduler`: slots, reserved P0 slot, P1 fairness, limits, asleep/warming rules, wake failure, host loss, cancellation, timeouts | backend-engineer | NFR-1, NFR-2, NFR-5 load tests; warm-up tests with `MockHost` and a fake clock |
| 5 | `enginehost`: single-flight wake, ambiguous-create reconcile, `WAKE_TIMEOUT_S`, idle watcher, max-uptime, boot reconcile, `RunPodHost` (REST, `httpx.MockTransport`), URL from pod id, `lls engine` | backend-engineer, security review | FR-27, T28, T32, T33 tests; no provider call in the test suite |
| 6 | Quotas, usage, P1 wake limits and awake allowance, `wakes` audit, GPU-seconds; `/admin/usage`, `lls usage` | backend-engineer, security review | FR-20, FR-21 (incl. wake limits, admin exempt, idle-timer rule), FR-23, T27 tests |
| 7 | Retention, sweeper, `lls content get/purge` | backend-engineer, security review | FR-24, FR-25, SM-7 canary test |
| 8 | `cost` meter, stages, cap behavior (GQ-9 A), `lls budget` with audit | backend-engineer | FR-22, NFR-8, T31 tests with a fake clock |
| 9 | `alerts`: stage records, `SmtpSender`, retry task, boot resume, `lls alerts test/status` | backend-engineer, security review | FR-34 tests with `MockSender`: once per stage per month across restarts, combined crossing, retries, sender failure never changes request outcome or cap; SMTP path tested against a local stub server only |
| 10 | Streaming pass-through with usage | backend-engineer | FR-5 tests |
| 11 | `tlsreload`; gateway Dockerfile (multi-arch); compose; `deploy/targets/oci-a1-gateway/` and `deploy/targets/runpod-engine/` (pinned CUDA image, flags, hash-check start command); cert renewal (built as a cron-run one-shot certbot container, `renew.sh`, AD-51, instead of the systemd timer first planned); `deploy/RUNBOOK.md` (written, never run) with the items below | infra-engineer | Images build locally if Docker runs; leanness scored; S3/S4/N1-N4 checklist |
| 12 | Replay harness for the three app shapes; `llama-bench` and cold-start timing step in the runbook | backend-engineer | Passes against the mock |
| 13 | API reference, operator guide (wake, wake limits, cap, top-up, alerts), invited-user onboarding (warm-up behavior, "not stored by the service", third-party GPU provider disclosure) | docs-writer | FR-32 coverage |

**Runbook items (human-run; now written in [deploy/RUNBOOK.md](../deploy/RUNBOOK.md), cycles 25-27):**
1. Oracle sign-up in a home region with A1 capacity; keep the account Free Tier only (Oracle docs: the card is not charged unless the account is upgraded; a temporary verification hold may appear); create A1 1 OCPU / 2 GB; budget alert.
2. Gateway security list: ingress 443 and 80 only; mirror in iptables; egress allows the SMTP submission port.
3. RunPod: create account, add $20 credit, auto-pay off, low-balance email on; create a Restricted API key with Pods scope only (v2 scopes `pods:read`, `pods:write`), store it as a 0400 file; verify the scope at first use (billing, team and user endpoints must fail); create a 25 GB network volume in a **Secure Cloud** data center with A5000 stock.
4. **Before go-live:** read RunPod's privacy, data and logging policy and its Trust Center (trust.runpod.io) and record the result in threat-model.md T26 (GQ-12). Confirm SOC 2 Type II scope covers Secure Cloud (RunPod states it does).
5. **Network volume at a $0 balance:** pods stop at $0 but storage keeps billing; if the balance stays at $0, RunPod may eventually terminate the volume (no day count documented) and the 18.6 GB re-download needs D7 approval again. Keep the balance above $0 (low-balance email); top up promptly at month start.
6. First wake downloads the weights (D7 approved); set `MODEL_SHA256`; measure tok/s and cold start; set `ENGINE_SLOTS` from measured VRAM; check whether RunPod offers a pod-side lifetime limit and, if so, set it to `HOST_MAX_UPTIME_H` (S16).
7. Email alerts: create an app password on an existing (ideally dedicated) mailbox, store it as a 0400 file, set the `ALERT_*`/`SMTP_*` vars, run `lls alerts test`.
8. No backup policy on the gateway data volume; keep `lls keys export` output off-box; after a rebuild, set the meter from the RunPod balance (T30).
9. Monthly: top up to exactly $20 on the 1st.
10. Domain check (deferred): Cloudflare and Google Cloud consoles; any hit can switch `TLS_MODE` to `hostname-acme`.

## 12. M2 extension points (leave, do not build)

| Extension point | Enables in M2 |
|---|---|
| `scheduler.submit(job, identity, session_id)` plain async call | In-process agent runtime on the always-on gateway shares tier, queue, budget, usage |
| `session_id` on every `requests` row (M2 direction only; not stored in M1, see PRD erratum E-1) | Usage per agent loop |
| One feature gate rejecting `tools`, `tool_choice`, `role: tool` | Flip the gate; `--jinja` on; Qwen3-30B-A3B-2507 is tool-call trained, 262k context |
| `Engine` and `EngineHost` interfaces | Bigger GPU or another provider by config |
| `alerts.Sender` interface | Other notifications (for example agent-loop failures) reuse it |
| SQLite migrations on the gateway | Session, memory, tool-audit tables live where the state already is |
| Tier table | Lower open-link tier |

## 13. Price and fact sources (checked 2026-11-20)

Plain-language summary of the provider facts for the human: [human-briefs/providers.md](human-briefs/providers.md).

| Fact | Source | Status |
|---|---|---|
| Oracle Always Free A1 = 2 OCPU / 12 GB; 10 TB egress; idle reclaim rule | docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm | verified |
| Oracle Free Tier: "Your credit card will not be charged unless you upgrade your account"; verification hold released by the bank | docs.oracle.com/iaas/Content/FreeTier/freetier.htm; oracle.com/cloud/free/faq | verified |
| OCI ephemeral public IP stays assigned when the instance is stopped | docs.oracle.com/iaas/Content/Network/Tasks/managingpublicIPs.htm (via search) | verified via search |
| Reclaim applies to Free Tier accounts only; PAYG keeps Always Free unbilled | Oracle community posts and docs (via search) | second-hand |
| RunPod Secure Cloud: A5000 $0.27/h, 3090 $0.50, A40 $0.59, L4 $0.69; network volume $0.07/GB-month; per-second billing; 1 h of credit needed to deploy | runpod.io/pricing, docs.runpod.io/pods/pricing | verified |
| RunPod at $0 balance: pods stopped (data kept if on a network volume); storage keeps accruing; a volume left unpaid "may eventually be terminated", no day count | docs.runpod.io/pods/pricing, docs.runpod.io billing pages (via search) | verified (no day count) |
| RunPod SOC 2 Type II (plus ISO 27001), scoped to Secure Cloud; reports via trust.runpod.io | runpod.io blog, docs.runpod.io security and compliance, trust.runpod.io (via search) | verified via search; report itself not read |
| RunPod Restricted API keys (per-API access) | docs.runpod.io/get-started/api-keys (via search) | partly verified |
| RunPod REST v1 retired 2026-11-15; v2 pod create/get/list/terminate fields, statuses, `cost` | docs.runpod.io/api-reference-v2 (`migrate-from-v1`, `pods/*`), fetched 2026-11-21 | verified; pod id charset and volume data-center pinning checked at first deploy |
| RunPod HTTP proxy 100 s limit; TCP ports give a public IP | docs.runpod.io/pods/configuration/expose-ports (via search) | verified via search |
| RunPod network volume typical 200-400 MB/s | docs.runpod.io/storage (via search) | verified via search |
| AWS g4dn.xlarge Spot $0.225/h; IPv4 $0.005/h; gp3 $0.08/GB-month; Budgets actions stop EC2 | instances.vantage.sh; aws.amazon.com; docs.aws.amazon.com | mixed (see cycle 6) |
| GCP g2-standard-4 Spot $0.423/h; pd-balanced $0.10/GB-month; free tier e2-micro | gcloud-compute.com; docs.cloud.google.com/free | third-party / verified |
| Hetzner cost-optimized plans unavailable; Contabo Cloud VPS 12 EUR 20 | hetzner.com; contabo.com | verified / conflicting |
| Qwen3-30B-A3B-Instruct-2507 Q4_K_M 18.6 GB, Apache 2.0 | huggingface.co/unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF | verified |
| Qwen3-8B Q4_K_M 5.03 GB, Apache 2.0 | huggingface.co/Qwen/Qwen3-8B-GGUF | verified earlier |
| tok/s estimates (30B-A3B on A5000 81-148; 3090 about 120) | willitrunai.com, llmrun.dev, gilesthomas.com (via search) | second-hand; measure at deploy |
| Let's Encrypt IP-address certificates, 160-hour lifetime | letsencrypt.org | verified earlier |

## 14. Review ledger (security comments S11-S21, cycle 7, answered once each)

Source: security-engineer round 1 on the revised ADRs (threat-model.md T7, T20, T21, T25-T34). Each answer is final (AP1); also logged in the matching ADR's Review Log.

| ID | Comment (short) | Decision | Reason (one line) | Lands in |
|---|---|---|---|---|
| S11 | Wake correctness: single-flight, adopt or terminate after create errors, `WAKE_TIMEOUT_S`, bounded retries | Accepted | Prevents duplicate and orphan billed pods for a few dozen lines | 5.2 steps 2-4; build step 5 |
| S12 | P1 forced-wake abuse: per-key wakes/day, global P1 awake allowance | Accepted | Approved by the human as GQ-11 A | 7.3; build step 6 |
| S13 | Provider key blast radius: file secret, scope check, rotation, balance never above $20 | Accepted | No new part; closes env-dump exposure | 8 N1; runbook 3, 9 |
| S14 | Proxy and GPU host see plaintext; reword P1 promise | Accepted | Approved by the human as GQ-12 A with disclosure and runbook policy check | ADR-0003; runbook 4; build step 13 |
| S15 | Engine URL from validated pod id; no redirects; strict size-limited parsing | Accepted | Stops key and prompt exfiltration at negligible cost | 5.2 step 4; `engine` |
| S16 | Gateway single point: reconcile, key-hash export, pod-side TTL, external uptime check, rebuild runbook | Accepted in part | External uptime monitor rejected: a third-party account (D3) for a loss the credit already bounds, with RunPod's low-balance email as the external detector; the rest accepted | 5.2 step 6; runbook 6, 8 |
| S17 | Cap bypass: budget check on every wake path, terminate retries, audited `lls budget set`, UTC month, top up exactly $20, admin `--force` | Accepted, except `--force` | No wake override at the cap: raising the cap is the one path, which matches GQ-9 | 5.2 steps 2, 5; 7.1 |
| S18 | Meter from create to confirmed terminate; actual rate; rate above `ENGINE_MAX_USD_H` aborts the wake | Accepted | Keeps layer 2 conservative at no cost | 5.2 step 4; 7.1 |
| S19 | Power-action rules: config-only wake args, exact name prefix plus deployment id, idempotent terminate, CLI-only, mocks refused in production | Accepted | Small guards that stop reaping or misconfig accidents | 2 `config`; 5.2 steps 2, 6 |
| S20 | GGUF SHA-256 and image digest pinned | Accepted | One config value; hash checked once per download, not per wake | 5.1 |
| S21 | Public `engine` state in `/readyz`; shared prompt-cache timing | Accepted (no change) | Low residual risk (T21, R10), as the reviewer proposed | 8 S6 |

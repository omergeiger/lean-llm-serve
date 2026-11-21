# lean-llm-serve - Design

Status: M1 approved at Gate 2 ("Gate 2 final": Design approved, cycle 8 version); ADR-0001 to ADR-0007 Accepted; M1 release-ready 2026-11-21. **M1.5 (web chat UI, PRD v5):** approved at the M1.5 Gate 2 (2026-11-21); section 15, ADR-0008 and ADR-0009 Accepted; U1 to U6 built; M1.5 release-ready 2026-11-21. M1.5 build order in [build-plan.md section 11](build-plan.md). M1 order of work in [build-plan.md](build-plan.md). Traces to PRD v5 (Approved v5); sections 1 to 14 were written against PRD v4, whose M1 requirements v5 leaves unchanged. Prices checked 2026-11-20. Provider background for the human: [human-briefs/providers.md](human-briefs/providers.md) (maintained by the architect).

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
| [0008](adr/0008-ui-delivery.md) | M1.5: UI served by the gateway under `/chat` (allow-list, headers) | full | Proposed |
| [0009](adr/0009-ui-frontend-stack.md) | M1.5: vanilla front end, in-house markdown, tests, Hebrew/RTL | full | Proposed |

ADR-0005 and ADR-0006 carry one-line M1.5 amendment notes (no new dependency; `x-lls-tier` on `GET /v1/models`), pending the M1.5 Gate 2.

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

Superseded as the order of work by [build-plan.md](build-plan.md) (cycle 9; as of cycle 28 steps 1-12 are done and the docs step is detailed in build-plan.md section 9); the table below is kept as the Gate 2 record, and the runbook items remain the infra-engineer's input. **M1.5 (web chat UI):** the order of work is build-plan.md section 11 (U1 to U6, refreshed in cycle 37 after the M1.5 Gate 2), with the design in section 15 below. Order of work after Gate 2 ("Design approved"). Each step lands with tests that run on the Mac with the mock engine, mock engine host and mock sender.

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

## 15. M1.5 - Web chat UI (PRD v5; ADR-0008, ADR-0009 Accepted at M1.5 Gate 2, 2026-11-21)

### 15.1 Summary

A single page at `https://<gateway-ip>/chat`, served by the existing gateway process from files held in memory (ADR-0008 A). Plain HTML, one CSS file and a few ES modules, no build, no framework, no new runtime dependency (ADR-0009 A). The page is an ordinary API client: `GET /v1/models` (key check, model name, tier), `POST /v1/chat/completions` with `stream: true`, and the unauthenticated `GET /readyz`. Nothing is stored for the UI on the server or in the browser. The only M1 change is the additive `x-lls-tier` header on `GET /v1/models`. Security review R-S-1 to R-S-13 is resolved in 15.10. No new host, process, store, port, secret or paid item.

### 15.2 Serving and headers (ADR-0008)

- **Module:** `src/lean_llm_serve/ui/serve.py` (about 60 lines); files in `src/lean_llm_serve/ui/static/`; one `package-data` line in `pyproject.toml`. The Dockerfile already copies the whole package (no change).
- **Routes (added only when `UI_ENABLED=1`, the default):** `GET|HEAD /chat` -> `index.html`; `GET|HEAD /chat/<name>` for each allow-listed file. The allow-list and content types are fixed in code: `.html` `text/html; charset=utf-8`, `.mjs` `text/javascript; charset=utf-8`, `.css` `text/css; charset=utf-8`, `.svg` `image/svg+xml`. Files are read once at startup; a missing file fails startup. `index.html` holds exactly one placeholder, `data-p0-days="__P0_CONTENT_DAYS__"` on `<html>`, which `serve.py` replaces at startup with the configured P0 content days (`settings.retention["P0"][0]`, an integer; startup fails if the placeholder count is not 1) before computing the ETag (R-S-2). No new header or route (FR-52). `/`, `/chat/` plus anything not listed, and every other unknown path keep the M1 JSON 404 (`not_found`). Other methods get the M1 JSON error. Exact path match only: encoded forms (`/chat/%2e%2e/app.py`) and path parameters (`/chat/app.mjs;x`) get the M1 JSON 404 (R-S-10). Static routes need no key, call no auth, quota or store code (also on HEAD and 304), set no cookie, and run under the same uvicorn `limit_concurrency=64` and timeouts as the API.
- **UI response headers (UI routes only; M1 API responses unchanged, FR-52):**

| Header | Value |
|---|---|
| `Content-Security-Policy` | `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'` |
| `X-Content-Type-Options` | `nosniff` |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=(), payment=()` |
| `Referrer-Policy` | `no-referrer` |
| `X-Frame-Options` | `DENY` |
| `Cross-Origin-Opener-Policy` | `same-origin` |
| `Cross-Origin-Resource-Policy` | `same-origin` |
| `Cache-Control` | `no-cache` (plus `ETag` = first 16 hex of the file's SHA-256; `If-None-Match` match -> 304) |

  `connect-src 'self'` enforces FR-36 (the key goes to no other origin) and FR-45. The Trusted Types directives make any HTML-string sink throw in browsers that support them; the code uses none (scan in 15.5), so they cost nothing and are ignored elsewhere. Trusted Types is a backstop only where supported; the primary barrier is no inline script plus the no-HTML-string renderer (R-S-6, R42). The same header set is sent on 200, HEAD and 304. `nosniff` is not added to M1 API responses (FR-52; JSON and SSE are not script gadgets under this CSP). No HSTS (ignored for IP hosts) and no HTTP redirect (FR-35).
- **`x-lls-tier` on `GET /v1/models`:** `list_models` returns the header from the authenticated identity (2 lines). Body, status and errors unchanged (ADR-0006 amendment note).
- **Config:** one new variable, `UI_ENABLED` (default `1`; `0` removes the routes), in `.env.example`.

### 15.3 Front-end modules (ADR-0009)

All under `ui/static/`. Only `app.mjs` touches the DOM; the rest are pure and tested under Node. Expected total 30-50 KB (NFR-15 limit 100 KB).

| File | Responsibility |
|---|---|
| `index.html` | Markup only: key form, thread, input, controls, status region. One `<script type="module" src="/chat/app.mjs">`; no inline script or style; root-relative URLs only. |
| `app.css` | Single column, usable from 360 px, system font stack, `color-scheme: light dark`, visible `:focus-visible`, CSS logical properties (RTL). |
| `app.mjs` | DOM glue: events, rendering the markdown tree to nodes, status and live regions, Stop, New chat, Forget key, Copy, Regenerate, leave-page prompt. |
| `api.mjs` | Holds the key in a module-scoped variable (page memory only); `models()`, `ready()`, `chatStream(messages, signal)` with `fetch` and `AbortController`. Every fetch sets `redirect: 'error'`, `credentials: 'omit'`, `cache: 'no-store'`, `referrerPolicy: 'no-referrer'` (R-S-7). |
| `sse.mjs` | Incremental SSE parser fed decoded text chunks (arbitrary splits, CRLF, comments, `[DONE]`, error frames). |
| `errors.mjs` | FR-8 code -> plain-language message and retry wording; fallbacks for non-JSON bodies and network errors. |
| `retry.mjs` | The FR-43 auto-retry decision (pure function of the fresh readiness result, retry count and elapsed time, 15.4). |
| `trim.mjs` | The FR-42 "continue with recent turns only" cut (15.4). |
| `markdown.mjs` | Safe subset parser: text -> plain object tree (no HTML strings); link check and bidi-control stripping. |
| `conversation.mjs` | Ordered list of `{role, content, state}` (`state`: done, streaming, stopped, failed, cut, note); builds the `messages` to send. |
| `icon.svg` | Page icon (no script, no `on*` attribute, no external reference; scanned). |

### 15.4 Behavior

- **Key (FR-36):** a form with a fixed hidden username field (`autocomplete="username"`) and a masked field (`autocomplete="current-password"`) so password managers can fill it. The key field also has `spellcheck="false"` and `autocapitalize="off"`; `autocomplete` stays `current-password` (OQ-11 a allows password-manager fill; R-S-7 `autocomplete="off"` rejected). Beside the field the page shows `location.origin`: "Enter your key only if this address is the one you were given" (R-S-8). On submit (default prevented; `form-action 'none'` blocks real submission) the page calls `GET /v1/models` with the bearer header. 200: keep the key in `api.mjs` only, clear the field, show model id and tier. 401: "key not accepted", ask again. 429 (failed-auth throttle): message with retry time. The key is never written to storage, cookies, URL, title, DOM attributes or console. Source code avoids identifier names that match the gate's secret-scan pattern (R-A-20). "Forget key" aborts any request and clears key, field and conversation; it drops the reference only (a JS string cannot be zeroed). On `pagehide` the key reference is dropped too, so a back/forward-cache restore asks for the key again (R-S-13). Visible error text never includes raw error objects or response headers (R-S-7). A 401 later in the session asks for the key again and keeps the typed message.
- **Send (FR-38, FR-40):** Send button; Enter sends and Shift+Enter adds a line on desktop; on touch (`(pointer: coarse)`) only the button sends. One request in flight per page; Send is disabled until it ends. Body: `model` (from `/v1/models`), `messages` (the conversation), `stream: true`; no `max_tokens` (the server applies the tier cap), no sampling, tool or session fields (FR-37).
- **Streaming (FR-39, NFR-17):** read `response.body` with a streaming `TextDecoder` into `sse.mjs`. Append `delta.content`; re-parse and re-render only the active turn, at most once every 100 ms (R-S-9); earlier turns are rendered once. Auto-scroll only when the user is already near the bottom. `finish_reason: "length"` -> "cut off at the length limit" note. An error frame, or a stream that ends without `[DONE]`, keeps the partial text, marks the turn failed and offers Retry (FR-42). `EventSource` is not used (it cannot send headers or POST).
- **Stop (FR-40, FR-16):** `AbortController.abort()` closes the connection (HTTP/1.1 on uvicorn), so the gateway removes the queued request or frees the slot and settles quota; partial text stays, marked stopped. A stopped partial answer stays in the conversation and is sent as an assistant turn next time; a failed turn's partial text is not sent (Retry replaces it).
- **Waiting and warming (FR-43):** until the first text, show "waiting" with elapsed seconds and "a cold start can take up to about 5 minutes". Readiness is fetched once after the key is accepted, every 5 s only while a request is waiting for its first text, once immediately before each automatic retry, and once after each turn ends; never otherwise. Auto-retry rule (`retry.mjs`, R-S-3): after `model_warming`, or a network error before the first text (a browser may drop a request held for a long P0 cold start), wait for the server's retry-after countdown (or less if a poll shows `ready`). Immediately before every automatic retry, fetch `/readyz` again (`cache: 'no-store'`). Continue only if that fresh response is HTTP 200 with a JSON body whose `engine` is exactly `"waking"` or `"ready"` (neither can start a new wake). Any other value (`asleep`, `draining`, an unknown string, a missing field), a fetch error, a non-200 status or an unparseable body stops auto-retry and offers a manual Retry (fail closed). Also stop after 5 automatic retries per send, when more than 300 s (NFR-6) plus the retry-after hint have passed since the first attempt, or when the user presses Stop. A manual Retry starts a new send with a fresh count. Each automatic retry is a normal request (it counts toward requests per minute).
- **Errors (FR-42):** every FR-8 code has a short message; codes with `retry_after_s` say when to retry ("in about 3 minutes", or "after midnight UTC" for day-scoped limits). The user's message stays in the input after any error.
- **Too long (FR-42, OQ-16 c):** on `request_too_large` with `param: "messages"`, show "This conversation is too long. Start a new chat." with New chat and "Continue with recent turns only". The latter (`trim.mjs`): read the server count and limit from the M1 message (`input is N tokens; the P1 input limit is M`, pinned by a contract test), else assume half; keep the newest whole user/assistant pairs, always the last user message, so the kept characters are at most 90% of `total x M/N`; add a visible note "earlier turns were left out of what is sent" and show the dropped turns dimmed above it; resend. Up to 3 automatic re-cuts within that one click (each refusal happens at the FR-7 check, before quotas and the queue, so it costs nothing and wakes nothing). If only the last message remains and is still too long: "Your message alone is too long; shorten it." Never automatic without the click; nothing stored.
- **Tier and data notice (FR-46, R-S-1, R-S-2):** from `x-lls-tier` on `GET /v1/models`. `N` is read from `document.documentElement.dataset.p0Days` (set by the server at startup from the configured P0 content days, 15.2), accepted only as a whole number 0 to 3650.
  - P0, N at least 1: "Admin key. Your messages and answers are stored by the service. Answers the service finished are stored for N days, even if the connection dropped, and an automatic retry may store a second copy. Prompts are processed by a third-party GPU provider. This conversation is lost when you reload or close the page." (`1 day` when N is 1.)
  - P0, N is 0: "Admin key. Your messages and answers are not stored by the service. ..." (same last two sentences).
  - P0, N missing or invalid: "... stored by the service for the operator's retention period (30 days by default) ..." (fallback).
  - P1: "Invited key. Your messages and answers are not stored by the service. Prompts are processed by a third-party GPU provider. This conversation is lost when you reload or close the page."
  - Header missing: show both P0 and P1 texts. A stored P0 turn holds the whole message list sent with it, which is why the notice names messages.
- **Markdown (FR-44):** block types: paragraph, bullet and numbered list (one nesting level), fenced code block (unclosed fences render as code while streaming), with headings shown as a bold paragraph; inline: code, bold, italic, links `[text](url)` and bare `http(s)://` URLs. Everything else, including raw HTML, images and tables, is text. Nodes are built with `createElement` and `textContent` only. Bidi control characters (U+202A to U+202E, U+2066 to U+2069) are stripped from link text, URLs and inline code (R-S-5, R-S-12). A link becomes `<a>` only when `new URL()` parses it with protocol `http:` or `https:` and no userinfo (`username` and `password` empty; otherwise it stays text). `href` is set from the parsed `url.href`, and the visible text is followed by the host in brackets, for example `text (evil.example)`, from `url.host` (punycode for IDN). It gets `target="_blank" rel="noopener noreferrer nofollow" referrerpolicy="no-referrer"`. No images are ever rendered, nothing is prefetched. The scanner is linear (no backtracking regex), caps emphasis nesting at 3 and list nesting at 1, and caps a turn at 20,000 rendered nodes; past the cap the rest of the turn is one text node (R-S-9).
- **Hebrew/RTL (FR-53, included):** `dir="auto"` on every block and on the input box; code blocks `dir="ltr"`; inline code `unicode-bidi: isolate`; logical CSS properties.
- **Should items:** Copy (FR-47, `navigator.clipboard.writeText` of the raw text; HTTPS is a secure context), Regenerate (FR-48, resend up to the last user message, replace the last assistant turn), leave-page prompt (FR-49, `beforeunload` while the conversation is not empty; best effort on iOS). All three are in: each is a few lines.
- **Accessibility (NFR-19):** all controls are `<button>` or labelled inputs; one `role="status"` polite live region for waiting, warming, done and stopped; errors in `role="alert"`; streamed text itself is not announced token by token.

### 15.5 Tests (FR-50; all on the Mac with the mock engine, no network)

| Test | Kind | Covers |
|---|---|---|
| `tests/ui/*.test.mjs` | Node built-in runner, no packages | SSE parser splits and frames; every FR-8 code mapped; retry rule table (fresh `waking` and `ready` continue; `asleep`, `draining`, unknown state, missing field, fetch error, non-200 and unparseable body stop; stale poll said `waking` but fresh says `asleep` stops; `ready` flapping to `asleep` stops; 6th retry refused; time limit; Stop); notice text for P0 with N = 30, 1, 0, missing and invalid, and P1, all P0 variants naming messages; trim cuts, note, last-message case, sample M1 message; markdown subset, raw HTML and `<script>` as text, `javascript:`/`data:` links as text, unclosed fence, `dir` on blocks, adversarial inputs (50k `*` or `[`, 1 MB on one line, deeply nested lists) parse in under 200 ms and respect the node cap; links: `href` equals parsed `url.href`, host suffix shown, userinfo URL as text, IDN host shown as punycode, bidi controls stripped from link text, URL and inline code; conversation messages, stopped vs failed turns, regenerate |
| `tests/unit/test_ui_js.py` | pytest | Runs `node --test tests/ui/` (60 s timeout); fails with a clear message if `node` is missing |
| `tests/unit/test_ui_assets.py` | pytest | NFR-15 total size of `ui/static/` at most 100 KB; allow-list equals the directory; no absolute external URL (`scheme://` or `//host`); no forbidden API (`innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function`, string timers, `localStorage`, `sessionStorage`, `indexedDB`, `document.cookie`, `console.`, `sendBeacon`, `DOMParser`, `createContextualFragment`, `srcdoc`, `import(`, `createElement('script')` in any quoting, `setAttribute` with `on*` or `style`, `new Worker`, `postMessage`, and bracket access with a string literal or concatenation such as `['inner'+'HTML']`); no inline `<script>` body or `style=` in HTML; `icon.svg` has no `<script>`, no `on*` attribute and no external reference; `index.html` has exactly one `__P0_CONTENT_DAYS__` placeholder; every `fetch(` in `api.mjs` sets the four R-S-7 options; gate secret-scan pattern clean |
| `tests/integration/test_ui_static.py` | pytest, TestClient | Each UI route: 200, content type, exact header set (NFR-20) on 200, HEAD and 304, the CSP equal to the 15.2 string and free of `unsafe-inline`, `unsafe-eval` and `*`, no `Set-Cookie`, ETag 304; `/`, `/chat/`, `/chat/x`, `/chat/../app.py`, `/chat/%2e%2e/app.py`, `/chat/app.mjs;x` -> M1 JSON 404; `UI_ENABLED=0` -> 404; served `index.html` has `data-p0-days` equal to the configured P0 days (default 30, and a `RETENTION_TIER_FILE` with P0 7 gives 7) and its ETag changes with it; static requests leave auth throttle and quota state unchanged; M1 API responses carry none of the UI headers; `x-lls-tier` on `GET /v1/models` for P0 and P1 |
| `tests/integration/test_ui_live.py` | pytest, real uvicorn subprocess on 127.0.0.1, mock engine | SM-10: 20 trials each of Stop while running (slot freed: the next request streams within 2 s at `ENGINE_SLOTS=1`) and Stop while queued (removed: a new request is admitted, not `queue_full`, within 2 s); SM-9 store check (a UI-shaped streamed session leaves exactly the rows a non-UI client leaves under FR-24, P1 text nowhere); SM-8 local (page, models, streamed answer). Process stopped in a `finally` |
| `tests/unit/test_limits.py` (added case) | pytest | Contract: the FR-7 message keeps the `input is N tokens; the P<n> input limit is M` form that `trim.mjs` reads |
| Existing M1 suite | pytest | Passes with no assertion changed (FR-52) |
| `docs/ui-manual-checklist.md` | manual, human runbook step at first M1.5 deploy | DOM and keyboard, NFR-18 browsers and 360 px, NFR-19, NFR-16 timing, SM-8 deployed, SM-9 network panel, password-manager fill, Hebrew/English sample, iOS leave-page prompt, IP certificate accepted (A-11) |

### 15.6 Interpretations (no PRD change; for the orchestrator's assumed-decision list)

1. Auto-retry also fires when a fresh readiness fetch says `ready` (FR-43 says "only while waking"; `ready` cannot start a wake, which is the rule's purpose). Any other or unreadable state stops it; at most 5 per send (AD-66, R-S-3).
2. A network error before the first text, while readiness says `waking`, is handled like `model_warming`.
3. Stopped partial answers are sent as context next turn; failed partial text is not.
4. Headings render as a bold paragraph; images and tables stay text (FR-44 subset).
5. The P0 notice takes the configured P0 content days from the server (`data-p0-days` in `index.html`, R-S-2) and names messages and answers (R-S-1; FR-46 wording clarification, later reworded again by erratum E-3, for the PM, AD-70).
6. `UI_ENABLED` switch, default on.
7. The trim reads the limit from the M1 error message text, pinned by a contract test, with a fallback.
8. The path is `/chat`.

### 15.7 Security points (for the security-engineer)

1. Public static routes (FR-35 exception): fixed allow-list in memory, no path resolution, GET/HEAD only, no user data, no cookies; `UI_ENABLED=0` removes them.
2. CSP and header values in 15.2, on UI responses only; check Trusted Types enforcement and the absence of `unsafe-inline`.
3. Key handling: module memory only, field cleared after acceptance, never in storage, URL, title, DOM or console; password-manager fill allowed (OQ-11 a; onboarding warns about shared computers).
4. Output rendering: tree to DOM with `textContent` only; link scheme allow-list; no images; forbidden-API scan; linear parser against hostile input (ReDoS).
5. Prompt-injected links: shown, never followed or prefetched; `noopener noreferrer`, `referrerpolicy=no-referrer`.
6. `connect-src 'self'` as the enforcement of FR-36 and FR-45; external-URL scan.
7. Framing blocked twice (`frame-ancestors 'none'`, `X-Frame-Options`).
8. Auto-retry cannot start a new wake (15.4 rule); readiness polled only while waiting; key typos hit the existing failed-auth throttle.
9. Retention notice accuracy: configured days, messages named (15.4, R-S-1, R-S-2).
10. Phishing: a look-alike page on another IP could collect keys; onboarding tells users to check the exact address. Threat-model entries to add: XSS via model output, key theft via XSS, clickjacking, look-alike page.
11. No CORS added; cross-origin pages still cannot read API responses.

### 15.8 M2 extension points (leave, do not build)

- The conversation is a plain ordered list mapping 1:1 to `messages`: M2 can add `session_id`, server history and tool-call blocks without a rewrite. No session id is sent (E-1 stays).
- The renderer switches on block type: a tool-call or tool-result block is one more case.
- Nothing is stored on the server for the UI, so M2 memory has no UI state to work around.

### 15.9 PRD alignment

No PRD change request. FR-53 is included (low effort, low risk). NFR-15 stays at 100 KB.

### 15.10 Security review decisions (round 1, R-S-1 to R-S-13; AP1, decided once)

| ID | Decision | Reason | Built in |
|---|---|---|---|
| R-S-1 | Accepted (Gate 2 condition) | P0 stores the whole message list, so the notice names messages and answers | U2 (text), U3 |
| R-S-2 | Accepted (Gate 2 condition) | Server substitutes configured P0 days into `index.html`; no stale "30 days", no M1 API change | U1, U3 |
| R-S-3 | Accepted (Gate 2 condition) | Fresh `/readyz` before each retry, exact `waking`/`ready` only, fail closed, 5 per send | U2, U3 |
| R-S-4 | Accepted, except global `nosniff` on M1 API | `Permissions-Policy`, `object-src 'none'` and pinned CSP tests are free; FR-52 keeps M1 responses unchanged | U1 |
| R-S-5 | Accepted | Parsed `href`, host suffix, userinfo as text, bidi stripping blunt link phishing | U2 |
| R-S-6 | Accepted | Wider scan and `icon.svg` scan are test-only; Trusted Types stated as a backstop | U3 |
| R-S-7 | Accepted, except `autocomplete="off"` | Fetch options and attributes are one line each; OQ-11 (a) allows password-manager fill | U3 |
| R-S-8 | Accepted | Showing `location.origin` and a bookmark tip cost a line each | U3, U5 |
| R-S-9 | Accepted | 100 ms throttle and node cap bound the re-parse cost | U2, U3 |
| R-S-10 | Accepted | Same server limits already apply; two 404 test rows; no auth on static paths | U1 |
| R-S-11 | Accepted (no change) | Already covered; `Set-Cookie` test kept | U1 |
| R-S-12 | Accepted | Same stripping helper as R-S-5, applied to inline code | U2 |
| R-S-13 | Accepted | Onboarding names extensions and password managers; `pagehide` drops the key | U3, U5 |

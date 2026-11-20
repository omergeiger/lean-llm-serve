# lean-llm-serve - Design

Status: Proposed (Gate 2 answers round 1 applied; every ADR still pending the human). Traces to PRD v2 and the Gate 2 answers. A PRD v3 request is in section 10. Prices checked 2026-11-20.

## 1. Summary

Split hosting (wake option W4). An always-on **gateway** on a free Oracle Cloud Always Free Ampere A1 VM runs the **service** (a small Python ASGI app) and one SQLite file: auth, tiers, the priority queue, quotas, usage, retention, the cost meter and TLS (Let's Encrypt IP-address certificate). A separate **GPU engine host** (recommended: a RunPod Secure Cloud RTX A5000 24 GB pod) runs llama.cpp `llama-server` (CUDA build) with Qwen3-30B-A3B-Instruct-2507 Q4_K_M. The gateway creates the engine host on the first request after idle, returns `model_warming` (FR-8) or holds P0 in the queue while it starts, and terminates it after N idle minutes. Weights live on a RunPod network volume. The external spend cap is a prepaid RunPod credit with auto-pay off ($20); the gateway's meter is the second layer. Locally on a Mac, the engine is an in-process mock and the engine host is a mock, so the test suite needs no GPU, no weights and no network.

```
client (OpenAI SDK) --HTTPS :443 (IP cert)--> GATEWAY (Oracle A1 free, always on)
   service: guard -> auth -> limits -> budget -> scheduler -> engine adapter --HTTPS (provider proxy, per-wake key, always streamed)--> ENGINE HOST (RunPod A5000 pod, on demand)
      |                                     \-> engine-host adapter --RunPod REST (Restricted key)--> create / status / terminate pod      llama-server CUDA, 4 slots
      +-- SQLite (keys, usage, metadata, P0 content, meter)                                                                                weights on network volume
host systemd timer (12 h) -> one-shot certbot container (port 80 for seconds) -> cert files -> service reloads them
```

| ADR | Decision | Kind |
|---|---|---|
| [0001](adr/0001-serving-stack.md) | Hosting + engine + model + wake behavior (W4) | full |
| [0002](adr/0002-queue-scheduling.md) | Priority queue and scheduling (slots 2 -> 4) | full |
| [0003](adr/0003-auth.md) | API keys, pre-auth protection, TLS, engine link | full |
| [0004](adr/0004-cost-control.md) | External cap, in-service meter, behavior at cap | full |
| [0005](adr/0005-language-stack.md) | Language, stack and dependencies | full |
| [0006](adr/0006-api-shape-streaming.md) | OpenAI-compatible chat-completions, streaming | confirm |
| [0007](adr/0007-tiers-retention.md) | Two tiers by key, per-tier retention | confirm |

## 2. Components

All in one Python package `lean_llm_serve` (module names indicative). Only `enginehost` adapters know any provider API; the core imports none of them.

| Module | Responsibility | PRD |
|---|---|---|
| `config` | Env vars plus an optional TOML file (stdlib `tomllib`) for the tier table and deploy profile. Validated at startup; invalid retention fails closed. | FR-19, FR-28 |
| `api` | Starlette routes: `/v1/chat/completions`, `/v1/models`, `/healthz`, `/readyz`, `/admin/usage`. Validation, OpenAI error shape. | FR-1..8, FR-23, FR-26 |
| `guard` | Pre-auth protection: body-size cap, per-IP failed-auth throttle (in memory), header/keep-alive timeouts passed to uvicorn. | NFR-13, T1, T15 |
| `auth` | Bearer key lookup (SHA-256 hash), 30 s cache. Key -> identity, tier, quota overrides. | FR-9..12 |
| `limits` | FR-7 token limits, default `max_tokens`, `n > 1` rejected, requests/min (in memory), tokens/day (reserve then settle, persisted). | FR-7, FR-21 |
| `scheduler` | Two-level queue, slot pool, P0 reserved slot, P1 per-key fairness, depth/wait limits, asleep/warming handling, cancellation. Plain async `submit()`. | FR-13..18, FR-26 |
| `engine` | `Engine` interface (`chat`, `chat_stream`, `tokenize`, `health`). `LlamaCppEngine` (httpx, always streams upstream, sends the per-wake bearer key) and `MockEngine`. | FR-1, FR-3, FR-5, FR-29 |
| `enginehost` | `EngineHost` interface (`wake`, `sleep`, `status`, `list_orphans`) returning the engine URL and hourly rate. `RunPodHost` (REST via httpx), `StaticHost` (always-on engine, no-op), `MockHost` (fake clock, scripted delays and failures). Idle watcher and max-uptime ceiling call `sleep`. | FR-26, FR-27 |
| `structured` | `jsonschema` validation of final output; failure -> `structured_output_failed`. | FR-3 |
| `store` | SQLite (WAL, `secure_delete=ON`), migrations by `PRAGMA user_version`, hourly retention sweeper. | FR-20, FR-24, FR-25 |
| `cost` | Engine-awake meter (exact, from `enginehost` events), rates from config or provider response, budget stages, cap state persisted. | FR-22, FR-23, NFR-8 |
| `tlsreload` | Re-reads cert and key files into the live `ssl.SSLContext` when their mtime changes (stdlib `ssl`). | ADR-0003 |
| `cli` | `lls keys create/list/set/revoke`, `lls content get/purge`, `lls usage`, `lls budget`, `lls engine wake/sleep/status`. Runs against the same SQLite file and a local admin socket via `docker compose exec`. | FR-11, FR-23, FR-25 |

### Request path (`POST /v1/chat/completions`)

1. Guard: body over `MAX_BODY_BYTES` -> 413; IP in failed-auth cooldown -> 429. 2. Auth -> 401/403 (a failure counts against the IP; the key is never logged or echoed). 3. Validate body; reject reserved M2 fields with `unsupported_feature`; `session_id`/`user` limited to 64 chars of `[A-Za-z0-9_-]` (FR-33). 4. Count input tokens (engine `/tokenize` when awake; otherwise chars/3 upper estimate, settled after); apply default `max_tokens` if absent; check FR-7. 5. Budget stage (ADR-0004). 6. Quota check and reservation (`prompt + max_tokens`). 7. Scheduler admission; if the engine host is asleep, trigger `wake` (section 5.2). 8. Engine call with the remaining total-time budget (FR-17); client disconnect cancels it and settles the quota (FR-16). 9. Structured-output validation. 10. Settle usage, reset the idle timer, write metadata (all tiers) and content (P0 only), respond with `x-lls-tier` and `x-lls-queue-wait-ms`.

## 3. Scheduling details (ADR-0002)

All values are env vars, set per deploy profile.

| Setting | GPU A (recommended, A5000 + 30B-A3B) | GPU B (T4 + 8B) | CPU D (always on) |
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
- **Asleep and warm-up (FR-26):** the first admitted request while asleep calls `wake`. While waking, P1 gets `model_warming` with retry-after = expected remaining wake time (moving average of measured wakes). P0 waits in the queue (300 s covers the expected cold start); if its wait expires while still warming, it gets `model_warming`, not `queue_wait_timeout`. If `wake` fails (no GPU free, provider error), queued requests get `model_warming` with retry-after 60 s and the gateway retries with backoff; insufficient balance maps to `budget_cap_reached`.
- **Crash (NFR-10):** the gateway queue is in memory; on restart clients see a connection error or 5xx and retry. Usage is written per request. At boot the gateway lists its engine hosts (name prefix) and terminates any it does not track.
- **Engine host lost mid-request** (pod failure, external stop at $0 balance): running requests fail with `model_warming` (retriable) and the host state resets to asleep.
- **NFR-5:** the service handles at least 4 in-flight and 100 queued requests (tested with the mock at `ENGINE_SLOTS=4`).

## 4. Data model (SQLite on the gateway, `DATA_DIR/lls.db`, mode 0600)

| Table | Content | Retention |
|---|---|---|
| `keys` | id, name, tier, sha256 hash, 8-char prefix, quota overrides, created, revoked_at | until deleted |
| `requests` | id, ts, key_id, tier, model, session_id, tokens in/out, queue_ms, gen_ms, outcome, cold (bool) | 30 d all tiers |
| `content` | request_id, messages JSON, completion | P0 only, 30 d; P1 never written |
| `usage_daily` | key_id, day, requests, tokens | 400 d |
| `meter` | month, engine_awake_s, wakes, wake_failures, rate_usd_h, fixed_usd, cap_state | kept |
| `engine_hosts` | host id, created, terminated, rate | 400 d |

Retention comes from the tier table; missing or invalid `content_days` means 0 and fails startup validation. Logs carry allow-listed metadata fields only, never bodies or keys. No content ever reaches the engine host's disk: llama-server runs without prompt logging, and the network volume holds only weights. Runbook: no automatic snapshots or backups of the gateway volume (T13).

## 5. Model, engine and wake lifecycle (ADR-0001 A)

### 5.1 Model and sizing

- **Model:** Qwen3-30B-A3B-Instruct-2507, GGUF Q4_K_M, 18.6 GB, Apache 2.0, non-thinking only, 262,144 native context, tool-call trained (M2). MoE with about 3B active parameters, so it decodes like a 3B model on bandwidth. Fallback by config only: Qwen3-8B Q4_K_M (5.03 GB, Apache 2.0, run non-thinking), shorter cold start, weaker on exact quoting; it is the model for option B.
- **VRAM (24 GB):** weights 18.6 GB + KV cache 4 slots x 8k tokens with `q8_0` (48 layers x 4 KV heads x 128 dims x K+V, about 52 KB/token, about 1.7 GB) + compute buffers about 1-1.5 GB = about 21.5-22 GB. Fits; verify with the real allocator at first deploy. If tight, 3 slots or 6k context per slot.
- **Engine flags:** `--parallel 4 --ctx-size 32768 --cache-type-k q8_0 --cache-type-v q8_0 --flash-attn --jinja -ngl 99 --api-key $ENGINE_KEY --host 0.0.0.0` (flag spellings verified in the build step). Prompt caching on by default, so DebatingAgents' growing transcript and Tutor's chained calls prefill only new tokens. No `--verbose`, no prompt logging.
- **Weights:** on a 25 GB RunPod network volume in one data center. First wake downloads them once into the volume (`-hf` with the cache dir on the volume); 18.6 GB needs the human's approval (D7). Never in the repo, never on the Mac.

### 5.2 Wake lifecycle (W4)

1. Asleep: no engine host exists; cost is the network volume only.
2. Wake (first admitted request, or `lls engine wake`): generate a random per-wake engine key; `POST` create pod: pinned CUDA image digest, network volume id (pins the data center), ordered GPU list `ENGINE_GPU_TYPES` (default A5000, then 3090, A40, L4; all fit the model), `ENGINE_MAX_USD_H`, Secure Cloud, the HTTP port, env with the key. Field names verified against RunPod's API in the build step.
3. Poll `status`, then `GET /health` on the proxy URL until the model is loaded; record the actual hourly rate for the meter.
4. Ready: dispatch queued work (P0 first).
5. Sleep: after `IDLE_MINUTES=15` with no authenticated admitted request, or `HOST_MAX_UPTIME_H=8` awake, or at the cap: drain running requests (up to `REQUEST_TIMEOUT_S`), then terminate the pod. Terminate, not stop: a stopped pod can resume with no GPU free on its machine, and terminate leaves no container-disk charge.

**Cold start estimate:** pod placement 10-60 s + image pull 30-90 s (less if cached on the host) + model load 18.6 GB at 200-400 MB/s (RunPod's documented typical network-volume speed) = 47-93 s, so about **1.5-4 min**. Proposed NFR-6 cold-start limit: **5 min**. Qwen3-8B cuts the load step to about 15-25 s.

**Gateway sizing:** A1 Flex 1 OCPU / 2 GB (inside the 2 OCPU / 12 GB Always Free allowance). Small memory keeps memory use above Oracle's 20% idle threshold so the VM is not "idle" under the reclaim rule (rule verified 2026-11-20; how Oracle measures memory is unverified: check the instance metrics after the first week). If reclaim still happens: upgrade the Oracle account to Pay As You Go (Always Free resources stay unbilled; reclaim is reported to target Free Tier accounts only, second-hand) with a $1 budget alert, or move the gateway (one deploy-target folder).

**CPU fallback on the gateway while the GPU wakes:** not recommended for M1. A 2 OCPU / 12 GB A1 could run Qwen3-4B-Instruct-2507 at about 6-9 tok/s, but a second model is a PRD v2 non-goal, an 800-token TextAuditAI answer would take 1.5-2.5 min on CPU (about the cold start), and it adds a second container on the gateway. The seam stays: a composite `Engine` could route to a fallback later if the PRD allows it.

### 5.3 Engine comparison (unchanged choice)

| Engine | Structured output | Streaming | GPU + CPU | Notes |
|---|---|---|---|---|
| **llama.cpp server** (recommended) | json_schema via grammar | SSE | both, one API | Single binary; fixed slots match our scheduler; same engine on every option |
| Ollama | json_schema | yes | both | Adds a model manager; no gain |
| vLLM | xgrammar | yes | GPU | Better batching, larger image, slower cold start; no need at 4 slots |

## 6. Hosting options and cost (ADR-0001)

Typical month assumes 45 GPU-awake hours (about 1.5 h/day including 15 min idle tails). tok/s are estimates from second-hand benchmarks and bandwidth math; the runbook measures them with `llama-bench` at first deploy. Prices checked 2026-11-20.

| Option | Idle / typical / $20 buys | Hourly | Est. generate tok/s (warm) | Leanness /12 |
|---|---|---|---|---|
| **A: Oracle free gateway + RunPod Secure A5000 24 GB, Qwen3-30B-A3B** | $1.75 / $13.90 / about 67 h | $0.27 | 80-120 | 9 |
| B: Oracle free gateway + AWS g4dn.xlarge Spot (T4 16 GB), Qwen3-8B | $2.40 / $12.75 / about 76 h | $0.225 + $0.005 IPv4 | 20-40 | 8 |
| C: GCP e2-micro free gateway + g2-standard-4 Spot (L4 24 GB), Qwen3-30B-A3B | $5.00 (+ $3.65 if the gateway IP is billed) / $24.15 / about 35 h | $0.423 + $0.0025 IP | 40-75 | 8 |
| D: Always-on CPU fixed-price VPS, 12 vCPU / 48 GB, Qwen3-30B-A3B | about $22-28 fixed | n/a | 8-15 | 11 |

Fixed parts: A 25 GB network volume x $0.07; B 30 GB gp3 x $0.08; C 50 GB pd-balanced x $0.10 (G2 needs balanced or SSD). D is Contabo Cloud VPS 12 class at EUR 20 excl. VAT / EUR 25 incl. on the plan list (EUR at about 1.10 USD); Contabo's own product page showed conflicting figures, and every Hetzner cost-optimized plan was "currently unavailable" on 2026-11-20.

### Estimated time per reference use case (warm; add the cold start, 1.5-4 min, to the first request after idle)

Shapes: DebatingAgents moderator (about 300 new input tokens with a cached transcript, 150 output, max 256) and speaker turn (up to 1,500 output, streamed); TextAuditAI (1.6k input, 800 typical / 1,500 max output, schema-constrained); Tutor step (about 600 output).

| Option | Moderator | Speaker turn (first token / full 1,500) | TextAuditAI 800 / 1,500 out | Tutor step |
|---|---|---|---|---|
| A | 1.5-2.5 s | under 1 s / 13-19 s | 8-11 s / 14-20 s | 5-8 s |
| B | 4-8 s | about 1 s / 38-75 s | 22-42 s / 40-77 s (can miss 60 s) | 15-30 s |
| C | 2-4 s | under 1 s / 20-38 s | 12-21 s / 21-39 s | 8-15 s |
| D | 13-25 s | 3-6 s / 100-190 s | 70-130 s / 120-220 s | 40-75 s |
| PRD target | 10 s (NFR-4) | 2 s TTFT (NFR-4) | 60 s at 1,500 out (NFR-3) | 10-30 s (PRD 3.3) |

- **A** meets NFR-3 and NFR-4 warm with margin (estimate). **B** meets NFR-4 but NFR-3 is at risk on 1,500-token outputs. **C** meets both at about $24 typical. **D** misses both.
- **What $50 buys on top (A):** about 175 A5000 hours/month: warm through a working day with `IDLE_MINUTES=60`, so cold starts drop to about one per day; or an A40 48 GB ($0.59/h, about 80 h) for a larger model or longer context; or the same hours with headroom for a busier month.

### Wake options (CR-1), summary

W1 manual and W2 schedule leave callers with connection errors and a changing pod URL while stopped (RunPod has no native schedule, so W2 needs an external scheduler). W3 adds a Worker in a third provider holding the RunPod key and still keeps auth and queue on the GPU side. W4 adds one free VM, gives a stable URL with T1, FR-8 errors while waking, and exact awake-time metering. Full table in ADR-0001.

## 7. Cost control (ADR-0004)

- **External cap (layer 1):** RunPod prepaid credit, auto-pay off. Runbook: on the 1st of each month, top up so the balance is $20; low-balance email on. RunPod stops all pods at $0. Oracle account kept Free Tier only.
- **In-service meter (layer 2):** `estimate = fixed_usd + engine_awake_hours * rate_usd_h`, awake time from the gateway's own wake/sleep events (exact), rate from the provider response or `ENGINE_MAX_USD_H`. Stages: warn 70% (`budget_warn` in `/readyz`, figures in the P0 report), P1 cutoff 85%, cap 100%.

| Setting | A (recommended) | B | C | D |
|---|---|---|---|---|
| External cap | prepaid $20 | AWS budget action stop at $13 | alerts only (or function, needs approval) | fixed price |
| `BUDGET_MONTHLY_USD` | 20 | 20 | 20 | 0 (meter inert) |
| `COST_FIXED_MONTHLY_USD` / rate | 1.75 / from provider (max 0.59) | 2.40 / 0.23 | 5.00 / 0.43 | n/a |
| Idle-cost target (NFR-7) | $2 | $3 | $9 | fixed |
| Cold-start limit (NFR-6) | 5 min | 5 min | 5 min | n/a |
| `IDLE_MINUTES` / `HOST_MAX_UPTIME_H` | 15 / 8 | 15 / 8 | 15 / 8 | off / off |
| Worst-case overshoot | $0 over credit | about $8.30 over trigger, total under $22 | unbounded by provider | $0 |

- **Behavior at cap (A1, W4 form):** refuse all new generation (P0 and P1) with `budget_cap_reached` (retry-after = start of next month); let running requests finish up to `REQUEST_TIMEOUT_S` (the NFR-8 allowance); persist `cap_state`; terminate the engine host. The free gateway stays up and keeps refusing, so callers get the documented error. Raising the cap: top up, then `lls budget set <usd>` (stored in SQLite, no redeploy). Proposed as a refinement of A1 for the human to confirm (ADR-0004).
- **Idle timer:** reset only by authenticated, admitted generation requests (T5).

## 8. Security controls (from the threat model, S1-S10; new items for the split marked N)

| ID | Control in the design | Where |
|---|---|---|
| S1 | `MAX_BODY_BYTES=1048576`; per-IP failed-auth throttle (10 failures/min -> 429 for 5 min, in memory); uvicorn `timeout_keep_alive=5`, `limit_concurrency=64`; key never logged | `guard`, ADR-0003 |
| S2 | Engine-awake meter; idle reset by authenticated admitted requests only; gateway enforces `HOST_MAX_UPTIME_H`; prepaid balance bounds a gateway failure | section 7, ADR-0004 |
| S3 | Gateway: firewall and host iptables allow 443, and 80 for ACME; service non-root; no Docker socket. Engine host: only the provider's HTTPS proxy port; every request needs the per-wake engine key | ADR-0001, ADR-0003 |
| S4 | certbot, engine and base images pinned by digest; TLS key 0600; expired or missing cert fails closed | ADR-0003 |
| S5 | One admin key per reference app (runbook) | runbook |
| S6 | `/readyz` returns `ready`/`not_ready`, `engine: asleep/waking/ready`, `budget_warn`; figures only in the P0 usage report | ADR-0004 |
| S7 | Retention fails closed; `PRAGMA secure_delete=ON` | `store` |
| S8 | Metadata fields length/charset limited; validation errors log code and field name only | `api` |
| S9 | Default `max_tokens` = tier cap when absent; `n > 1` rejected; quota settled on disconnect | `limits` |
| S10 | Not in M1 (key expiry); revoke covers it | ADR-0003 |
| N1 | Provider key (RunPod Restricted, Pods scope only) in an env var on the gateway, never logged; blast radius bounded by the prepaid balance | ADR-0003 |
| N2 | Per-wake engine key: random, held in gateway memory, passed to the pod at creation, discarded at terminate | `enginehost` |
| N3 | Engine traffic is TLS to the provider proxy, which terminates TLS (provider can see prompts, like any GPU host provider); no content written on the engine host | ADR-0003; security review |

## 9. Portability (Gate 2 design requirement)

| Seam | Mechanism | Moving providers means |
|---|---|---|
| Engine and model | `Engine` interface; `MODEL_NAME`, `MODEL_HF_REPO`, `MODEL_FILE`, `ENGINE_SLOTS`, `ENGINE_IMAGE` | Change env; another engine = one adapter class |
| Engine host power | `EngineHost` interface; `ENGINE_HOST=runpod\|static\|mock` (+ `aws-ec2`, `gcp-gce` later), provider settings as env | One adapter class (about 100 lines) per provider |
| Deploy target and packaging | Provider-neutral `deploy/compose.yaml` for the gateway; `deploy/targets/<name>/` (cloud-init, firewall notes, compose override) | Add one target folder |
| Cost-meter rates | `BUDGET_MONTHLY_USD`, `COST_FIXED_MONTHLY_USD`, `ENGINE_MAX_USD_H` (rate from provider when given) | Set the new rates |
| TLS and hostname | `TLS_MODE=ip-acme\|hostname-acme\|selfsigned\|off`, `TLS_HOSTNAME`, `TLS_CERT_FILE`, `TLS_KEY_FILE` | Change mode |
| Always-on single host | `ENGINE_HOST=static` with `ENGINE_URL` | Same code runs option D or any always-on GPU |

## 10. PRD interpretations and change requests (PRD v3 request for the product-manager)

- **CR-2 (NFR-3, NFR-4): closed by the budget raise.** On ADR-0001 A, NFR-3 and NFR-4 are met warm (estimate; measured at deploy). No new change request. If the human picks B, NFR-3 is at risk on 1,500-token TextAuditAI outputs (estimated 40-77 s vs 60 s); cost to close: switch to A (about +$1 per month at the same hours) or C (about +$11).
- **CR-1 (FR-27): resolved by W4 without changing FR-27's intent.** The next request wakes the engine host without operator action and gets a normal response or `model_warming` with retry-after. R-A-1 and R-A-2 (no error while stopped) no longer apply, because the gateway is always up.
- **Exact PRD v3 changes needed (human approval required, D4):**
  1. **NFR-9 Footprint:** replace "one host" with "an always-on gateway host (service and the one store) plus an on-demand engine host (inference engine only); at most one long-running process or container on each besides the one-shot certificate job". Drop "small always-on wake component" (the gateway is the wake component, reason in ADR-0001).
  2. **FR-27:** add "The billed engine host is released after N idle minutes; the gateway stays up, so requests during the wake get the model-warming error or wait in the queue. The engine host also stops after a configurable maximum awake time."
  3. **FR-31 and section 4 item 8:** "one cloud host of the chosen provider" becomes "the gateway host and the engine host of the chosen providers (up to two)".
  4. **A-4:** "One GPU engine host, woken on demand, behind one always-on gateway host, running one general model."
  5. **NFR-6 / NFR-7 values** stated as in the approved ADR: cold-start limit 5 min; idle cost at or below $2/month.
  6. **US-3, FR-22 and section 9 cost rules:** the hard cap is set in advance outside the service (prepaid credit or provider action), $20/month; the service's meter is a second layer with warn 70% and invited-user cutoff 85%; at the cap the engine host is released and the gateway refuses all generation (A1 refinement, if approved).
  7. **NFR-8:** "Monthly spend never exceeds the external cap; the service's own estimate stops generation no later than the cap plus requests already running."
  8. **FR-15 defaults:** record the approved values (P0 300 s, P1 120 s, P1 depth 10, P0 depth 20).
  9. **R-A-4 / DNS assumption:** no longer needed (IP-address certificate); close it.
- **FR-22:** spend is driven by engine-awake time, not tokens; per-key cost in reports is allocated by generation time.
- **FR-3 with FR-5:** `stream: true` with `response_format: json_schema` is rejected with `unsupported_feature`.
- **Model warm-up timing:** a TextAuditAI call that hits a sleeping engine fails its own 60 s give-up once; `lls engine wake` before a session avoids it.

## 11. Build plan

Order of work after Gate 2. Each step lands with tests that run on the Mac with the mock engine and mock engine host.

| # | Step | Owner | Done when |
|---|---|---|---|
| 1 | Skeleton, `config` (profiles), `.env.example`, error shape, `/healthz` `/readyz`, `MockEngine`, `MockHost` | backend-engineer | Config validation tests pass |
| 2 | `store` with migrations and `secure_delete`; `auth`; `guard`; `lls keys` CLI | backend-engineer, security review | FR-9..12, S1 tests (body cap, throttle), 100 keys |
| 3 | Chat completions and models through the adapter (always-stream upstream); FR-7 limits, default `max_tokens`, `n`; reserved M2 fields; metadata charset; structured output | backend-engineer | FR-1..4, FR-6..8, FR-33, S8, S9 tests; OpenAI SDK client test |
| 4 | `scheduler`: slots, reserved P0 slot, P1 fairness, limits, asleep/warming rules, wake failure, host loss, cancellation, timeouts | backend-engineer | NFR-1, NFR-2, NFR-5 load tests; wake and warm-up tests with `MockHost` and a fake clock |
| 5 | `enginehost`: interface, idle watcher, max-uptime, orphan reconcile, `RunPodHost` (REST, tested with `httpx.MockTransport`), `lls engine` | backend-engineer, security review | FR-27 tests; no provider call in the test suite |
| 6 | Quotas and usage; `/admin/usage`, `lls usage` | backend-engineer | FR-20, FR-21, FR-23 tests |
| 7 | Retention, sweeper, `lls content get/purge` | backend-engineer, security review | FR-24, FR-25, SM-7 canary test |
| 8 | `cost` meter (awake time), stages, A1 at cap (terminate host, gateway refuses), `lls budget` | backend-engineer | FR-22, NFR-8 tests with a fake clock |
| 9 | Streaming pass-through with usage | backend-engineer | FR-5 tests |
| 10 | `tlsreload`; gateway Dockerfile (multi-arch); compose; `deploy/targets/oci-a1-gateway/` and `deploy/targets/runpod-engine/` (pinned CUDA image, flags); systemd cert timer; `deploy/RUNBOOK.md` (written, never run) | infra-engineer | Images build locally if Docker runs; L2-L5 scored; S3/S4/N1-N3 checklist |
| 11 | Replay harness for the three app shapes, mock and (human-run) deployed host; `llama-bench` and cold-start timing step in the runbook | backend-engineer | Passes against the mock |
| 12 | API reference, operator guide (wake, cap, top-up), invited-user onboarding (incl. warm-up behavior) | docs-writer | FR-32 coverage |

**Notes for infra (runbook, human-run):** (1) Oracle sign-up in a home region with A1 capacity; keep the account Free Tier only; create A1 1 OCPU / 2 GB; budget alert. (2) Gateway security list: ingress 443 and 80 only; mirror in host iptables. (3) RunPod: create account, add $20 credit, keep auto-pay off, enable low-balance email, create a Restricted API key with Pods access only, create a 25 GB network volume in a Secure Cloud data center with A5000 stock near the Oracle region. (4) First wake downloads 18.6 GB of weights into the volume (approved under D7 first). (5) Measure tok/s and cold start; set `ENGINE_SLOTS` from measured VRAM. (6) No backup policy on the gateway data volume. (7) Monthly: top up to $20 on the 1st. (8) Domain check (deferred): Cloudflare dashboard -> Websites and Domain Registration; Google Cloud console -> Cloud DNS and Cloud Domains; any hit can switch `TLS_MODE` to `hostname-acme`. (9) If option C is chosen: reopen or create a Google Cloud billing account (the current one is Closed) and request GPU quota (`GPUS_ALL_REGIONS` and the regional L4 Spot quota).

## 12. M2 extension points (leave, do not build)

| Extension point | Enables in M2 |
|---|---|
| `scheduler.submit(job, identity, session_id)` plain async call | In-process agent runtime on the always-on gateway shares tier, queue, budget, usage |
| `session_id` on every `requests` row | Usage per agent loop |
| One feature gate rejecting `tools`, `tool_choice`, `role: tool` | Flip the gate; `--jinja` on; Qwen3-30B-A3B-2507 is tool-call trained, 262k context |
| `Engine` and `EngineHost` interfaces | Bigger GPU or another provider by config |
| SQLite migrations on the gateway | Session, memory, tool-audit tables live where the state already is |
| Tier table | Lower open-link tier |

M2 note: agent loops make many calls; the gateway's wake keeps the GPU up across a loop, and the meter attributes it by `session_id`.

## 13. Price and fact sources (checked 2026-11-20)

| Fact | Source | Status |
|---|---|---|
| Oracle Always Free A1 = 1,500 OCPU-h + 9,000 GB-h (= 2 OCPU / 12 GB); 10 TB egress; idle reclaim rule (CPU p95, network < 20%, memory < 20% for A1, over 7 days) | docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm | verified |
| OCI ephemeral public IP stays assigned when the instance is stopped | docs.oracle.com/iaas/Content/Network/Tasks/managingpublicIPs.htm (via search) | verified via search |
| Reclaim applies to Free Tier accounts only; PAYG keeps Always Free unbilled | Oracle community posts and docs (via search) | second-hand |
| RunPod Secure Cloud: A5000 $0.27/h, 3090 $0.50, A40 $0.59, L4 $0.69; network volume $0.07/GB-month; no ingress/egress fees; per-second billing; pods stop at $0 balance; 1 h of credit needed to deploy | runpod.io/pricing, docs.runpod.io/pods/pricing | verified |
| RunPod Restricted API keys (per-API access) | docs.runpod.io/get-started/api-keys (via search) | partly verified; per-resource scoping not available |
| RunPod HTTP proxy 100 s limit; TCP ports give a public IP | docs.runpod.io/pods/configuration/expose-ports (via search) | verified via search |
| RunPod network volume typical 200-400 MB/s | docs.runpod.io/storage (via search) | verified via search |
| AWS g4dn.xlarge on-demand $0.526/h, Spot $0.225/h; g6.xlarge $0.805 / $0.589; g5.xlarge $1.006 / $0.769 | instances.vantage.sh (data 2026-11-20); region filter not confirmed | third-party |
| AWS public IPv4 $0.005/h | aws.amazon.com/vpc/pricing | verified |
| AWS gp3 $0.08/GB-month | aws.amazon.com/ebs/pricing (example region, us-east-1 not named) | partly verified |
| AWS Budgets actions can stop specific EC2 instances; billing data updated at least once per day | docs.aws.amazon.com/cost-management/latest/userguide/budgets-controls.html, budgets-best-practices.html | verified |
| AWS Free plan excludes GPU instance types (paid plan needed) | AWS Free Tier FAQ and community reports (via search) | second-hand |
| GCP g2-standard-4 us-central1 on-demand $0.7068/h, Spot $0.423/h; pd-balanced $0.10/GB-month | gcloud-compute.com (updated 2026-11-18) | third-party |
| GCP free tier: e2-micro, 30 GB standard PD, 1 GB egress; GPUs not included; external IP not mentioned | docs.cloud.google.com/free/docs/free-cloud-features | verified |
| GCP T4 Spot price | Google pages show $0.161 and $0.1368 in different locales, region unclear | unverified (not used) |
| Hetzner cost-optimized CX/CAX plans all "currently unavailable"; CAX31 EUR 21.49, CX53 EUR 29.99 | hetzner.com/cloud/cost-optimized | verified |
| Contabo Cloud VPS 12 (12 vCPU / 48 GB) EUR 20 excl. VAT | contabo.com/en/vps (product page shows conflicting figures) | conflicting |
| Qwen3-30B-A3B-Instruct-2507 Q4_K_M 18.6 GB, Apache 2.0, non-thinking, 262k context | huggingface.co/unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF | verified |
| Qwen3-8B Q4_K_M 5.03 GB, Apache 2.0 | huggingface.co/Qwen/Qwen3-8B-GGUF (cycle 4) | verified earlier |
| tok/s: 30B-A3B on A5000 81-148 (estimator sites); on RTX 3090 about 120 (measured blog); T4 8B 19-42 (low confidence); L4 30B-A3B 21-76 (conflicting) | willitrunai.com, llmrun.dev, gilesthomas.com, llcuda.github.io (via search) | second-hand; measure at deploy |
| Let's Encrypt IP-address certificates, 160-hour lifetime | letsencrypt.org (cycle 4) | verified earlier |
| EUR/USD about 1.10 | cycle 6 search | unverified |

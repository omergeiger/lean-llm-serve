# lean-llm-serve - Design

Status: Proposed (every decision below is pending the human's answer on the ADRs). Traces to PRD v2 and the Gate 2 early answers. Prices checked 2026-11-20.

## 1. Summary

One always-on, CPU-only, free-tier VM (recommended: Oracle Cloud Always Free Ampere A1, 2 OCPU / 12 GB) runs two containers: the **service** (a small Python ASGI app) and the **inference engine** (llama.cpp `llama-server`, CPU build) serving one open-weight ~8B model (Qwen3-8B Q4_K_M). The service owns everything product-specific: auth, tiers, the priority queue, quotas, usage, retention and the cost guard. The engine only generates tokens. One SQLite file holds keys, usage, metadata and P0 content. TLS uses a free Let's Encrypt certificate for the host's IP address, renewed by a one-shot job (no domain needed). Locally on a Mac, the engine is an in-process mock, so the full test suite needs no GPU, no weights and no network.

The tradeoff is speed: CPU generation is roughly 3-5 output tokens/s, so NFR-3 and NFR-4 cannot be met at $0 or within $10 always-on. This is raised as PRD change request CR-2 (section 10). Because the host is always-on, CR-1 (FR-27 idle shutdown) no longer applies.

```
client (OpenAI SDK) --HTTPS :443--> service (pre-auth guard -> auth -> limits -> scheduler -> engine adapter)
                                        |                         --HTTP, internal network--> llama-server (CPU, 2 slots)
                                        +-- SQLite (keys, usage, metadata, P0 content, cost meter)
                                        +-- host-power action (sentinel file -> host systemd path unit -> poweroff)
host systemd timer (12 h) -> one-shot certbot container (port 80 for seconds) -> cert files -> service reloads them
```

| ADR | Decision | Kind |
|---|---|---|
| [0001](adr/0001-serving-stack.md) | Hosting + engine + model (+ idle behavior) | full |
| [0002](adr/0002-queue-scheduling.md) | Priority queue and scheduling | full |
| [0003](adr/0003-auth.md) | API keys, pre-auth protection, TLS without a domain | full |
| [0004](adr/0004-cost-control.md) | Cost meter, cap values, behavior at cap (A1) | full |
| [0005](adr/0005-language-stack.md) | Language, stack and dependencies | full |
| [0006](adr/0006-api-shape-streaming.md) | OpenAI-compatible chat-completions, streaming | confirm |
| [0007](adr/0007-tiers-retention.md) | Two tiers by key, per-tier retention | confirm |

## 2. Components

All in one Python package `lean_llm_serve` (module names indicative). Nothing in this table imports or calls any cloud provider.

| Module | Responsibility | PRD |
|---|---|---|
| `config` | Env vars plus an optional TOML file (stdlib `tomllib`) for the tier table and deploy profile. Validated at startup; invalid retention fails closed. | FR-19, FR-28 |
| `api` | Starlette routes: `/v1/chat/completions`, `/v1/models`, `/healthz`, `/readyz`, `/admin/usage`. Validation, OpenAI error shape. | FR-1..8, FR-23, FR-26 |
| `guard` | Pre-auth protection: body-size cap, per-IP failed-auth throttle (in memory), header/keep-alive timeouts passed to uvicorn. | NFR-13, T1, T15 |
| `auth` | Bearer key lookup (SHA-256 hash), 30 s cache. Key -> identity, tier, quota overrides. | FR-9..12 |
| `limits` | FR-7 token limits, default `max_tokens`, `n > 1` rejected, requests/min (in memory), tokens/day (reserve then settle, persisted). | FR-7, FR-21 |
| `scheduler` | Two-level queue, slot pool, P0 reserved slot, P1 per-key fairness, depth/wait limits, warm-up handling, cancellation. Plain async `submit()`. | FR-13..18, FR-26 |
| `engine` | `Engine` interface (`chat`, `chat_stream`, `tokenize`, `health`). `LlamaCppEngine` (httpx to OpenAI-compatible API) and `MockEngine`. | FR-1, FR-3, FR-5, FR-29 |
| `structured` | `jsonschema` validation of final output; failure -> `structured_output_failed`. | FR-3 |
| `store` | SQLite (WAL, `secure_delete=ON`), migrations by `PRAGMA user_version`, hourly retention sweeper. | FR-20, FR-24, FR-25 |
| `cost` | Host-uptime meter, rates from config, budget stages, cap state persisted. | FR-22, FR-23, NFR-8 |
| `power` | `HostPower` action from config: `none` or `sentinel:<path>`. Used at the cap and, in the stop-on-idle profile only, by the idle watcher. | FR-22, FR-27 |
| `tlsreload` | Re-reads cert and key files into the live `ssl.SSLContext` when their mtime changes (stdlib `ssl`). | ADR-0003 |
| `cli` | `lls keys create/list/set/revoke`, `lls content get/purge`, `lls usage`, `lls budget`. Runs against the same SQLite file via `docker compose exec`. | FR-11, FR-23, FR-25 |

### Request path (`POST /v1/chat/completions`)

1. Guard: body over `MAX_BODY_BYTES` -> 413; IP in failed-auth cooldown -> 429. 2. Auth -> 401/403 (a failure counts against the IP; the key is never logged or echoed). 3. Validate body; reject reserved M2 fields with `unsupported_feature`; `session_id`/`user` limited to 64 chars of `[A-Za-z0-9_-]` (FR-33). 4. Count input tokens (engine `/tokenize`; mock: chars/4); apply default `max_tokens` if absent; check FR-7. 5. Budget stage (ADR-0004). 6. Quota check and reservation (`prompt + max_tokens`). 7. Scheduler admission and wait (warm-up rules in section 3). 8. Engine call with the remaining total-time budget (FR-17); client disconnect cancels it and settles the quota (FR-16). 9. Structured-output validation. 10. Settle usage, write metadata (all tiers) and content (P0 only), respond with `x-lls-tier` and `x-lls-queue-wait-ms`.

## 3. Scheduling details (ADR-0002)

Values are per deploy profile; all are env vars. The CPU profile is the recommended one.

| Setting | CPU profile (recommended) | GPU profile (option C) |
|---|---|---|
| `ENGINE_SLOTS` (= llama-server `--parallel`) | 2 | 4 |
| `P1_MAX_SLOTS` (P0 reserved slot) | 1 | 3 |
| P1 in-flight per key | 1 | 1 |
| P0 max depth / max wait | 20 / 300 s | 50 / 45 s |
| P1 max depth / max wait | 10 / 120 s | 20 / 30 s |
| `REQUEST_TIMEOUT_S` (client may lower) | 600 | 120 |
| Retry-after default `avg_gen_s` before data | 120 s | 20 s |

- **P0:** FIFO, may use all slots. **P1:** starts only when the P0 queue is empty and a P1-eligible slot is free; picks the oldest request whose key has no request running (FIFO = aging, per-key cap = fairness). Never promoted into or ahead of P0. No preemption (FR-18).
- **Retry-after (P1):** `clamp(ceil((queued_p0 + queued_p1_ahead + 1) * avg_gen_s / slots), 5, 600)` seconds.
- **Warm-up (FR-26, fixed this revision):** while the engine is loading, P1 gets `model_warming` with retry-after = expected remaining load time. P0 waits in the queue; if its wait limit expires while the model is still loading, it gets `model_warming` (not `queue_wait_timeout`) with the same retry-after. `queue_wait_timeout` is used only when the model is ready.
- **Crash (NFR-10):** queue is in memory; on restart clients see a connection error or 5xx and retry. Usage is written per request.
- **NFR-5:** the service handles at least 4 in-flight requests and 100 queued (tested with the mock at `ENGINE_SLOTS=4`); the CPU deployment runs 2 slots because more parallel streams on 2 cores slow every stream.

## 4. Data model (SQLite, `DATA_DIR/lls.db`, mode 0600)

| Table | Content | Retention |
|---|---|---|
| `keys` | id, name, tier, sha256 hash, 8-char prefix, quota overrides, created, revoked_at | until deleted |
| `requests` | id, ts, key_id, tier, model, session_id, tokens in/out, queue_ms, gen_ms, outcome | 30 d all tiers |
| `content` | request_id, messages JSON, completion | P0 only, 30 d; P1 never written |
| `usage_daily` | key_id, day, requests, tokens | 400 d |
| `meter` | month, host_uptime_s, boots, cap_state | kept |

Retention comes from the tier table; missing or invalid `content_days` means 0 and fails startup validation. Logs carry allow-listed metadata fields only, never bodies or keys. Runbook: no automatic snapshots or backups of the data volume (they would extend P0 retention, T13).

## 5. Model and engine sizing (ADR-0001 option A)

- **Model:** Qwen3-8B, GGUF Q4_K_M, 5.03 GB, Apache 2.0, native 32k context, tool-call trained (M2). Run non-thinking (`--chat-template-kwargs '{"enable_thinking":false}'`, verify flag in build) so no reasoning tokens are spent. Fallback by config only: Qwen3-4B-Instruct-2507 Q4_K_M (2.5 GB, Apache 2.0, non-thinking only), about twice as fast, weaker on exact quoting.
- **Memory (12 GB):** weights 5.0 GB + KV cache 2 slots x 8k tokens f16 (about 147 KB/token, about 2.4 GB) + service and OS about 1.2 GB = about 8.6 GB. KV q8_0 halves the cache if longer contexts are needed. Model resident in RAM also keeps memory use above Oracle's 20% idle-reclaim threshold.
- **Engine flags:** `--parallel 2 --ctx-size 16384 --jinja --threads 2 --host 0.0.0.0` on the internal compose network only (no published port). Prompt caching is on by default, so DebatingAgents' growing transcript and Tutor's chained calls only prefill new tokens.
- **Weights:** downloaded on the cloud host into `MODEL_DIR` (default `~/.cache/lean-llm-serve/models/`). 5.03 GB, so the human approves the download (D7) as part of ADR-0001. Never in the repo, never on the Mac.

### Expected CPU performance (estimates; measured with `llama-bench` at deploy)

Data points (second-hand, via search; not measured by us): 4-core A1, Qwen2.5-3B Q4_K_M about 10.6 tok/s; Qwen3-8B Q8 about 6.1 tok/s (Ampere-optimized build). Scaled to 2 OCPU:

| Shape (2 OCPU A1) | Prefill tok/s | Generate tok/s | DebatingAgents moderator (300 new in, 150 out) | TextAuditAI (1.6k in, 800 out) | Tutor step (600 out) |
|---|---|---|---|---|---|
| Qwen3-8B Q4_K_M | 10-25 | 3-5 | 45-65 s | 3.5-6 min | 2-3.5 min |
| Qwen3-4B-2507 Q4_K_M | 25-50 | 6-9 | 20-30 s | 1.7-3 min | 1-1.7 min |
| PRD target | - | 30 (NFR-3) | 10 s (NFR-4) | 60 s (NFR-3) | 10-30 s (PRD 3.3) |

Streaming at 3-5 tok/s is close to reading speed, so DebatingAgents speaker turns stay usable when streamed. TextAuditAI's own 60 s give-up would fail every request until its timeout is raised (the app owner's separate decision; this repo does not change it).

### Engine comparison

| Engine | Structured output | Streaming | CPU ARM | Image | Notes |
|---|---|---|---|---|---|
| **llama.cpp server** (recommended) | json_schema via grammar | SSE | yes, arm64 build | about 100-200 MB CPU build (verify) | Single binary; fixed slots match our scheduler |
| Ollama | json_schema | yes | yes | larger | Wraps llama.cpp plus a model manager; no gain |
| vLLM (CPU) | xgrammar | yes | limited | multi-GB | Built for GPU batching; poor fit for 2 cores |

## 6. Hosting options and cost (ADR-0001)

Prices checked 2026-11-20 against provider pages (sources in section 12). Model Qwen3-8B Q4_K_M unless noted. "Gives up" is against PRD v2.

| Rank | Option | Monthly cost | Est. generate tok/s | TextAuditAI-shaped request | Gives up | Leanness /12 |
|---|---|---|---|---|---|---|
| 1 | **A: Oracle Always Free A1, 2 OCPU / 12 GB, always-on** | **$0** (1,500 OCPU-h + 9,000 GB-h free; 200 GB block; 10 TB egress) | 3-5 | 3.5-6 min | NFR-3, NFR-4 (CR-2); A1 capacity may be unavailable at sign-up (unverified); Oracle halved this tier in 2026 and could cut again | 11 |
| 2 | B: Oracle A1 Pay As You Go, 3 OCPU / 12 GB | $7.30 at $0.01/OCPU-h, or $9.57 at $0.013106 (two Oracle pages disagree; unverified which is current) | 4.5-7 | 2.5-4 min | Same gaps, about 1.5x faster; card on file can be billed | 10 |
| 3 | C: GCP g2-standard-4 Spot (L4 24 GB), stop on idle | about $0.28/h Spot (official page, column mapping unclear: partly verified); on-demand $0.7068/h verified; 50 GB disk and external IP extra (unverified, need approval) | 40-60 (est.) | about 20-40 s | Always-on: $10 buys about 25-30 awake h minus disk; CR-1 returns (manual wake); Spot preemption; GPU quota request; GCP trial credits exclude GPUs | 9 |
| 4 | D: Hetzner CX33, 4 shared x86 vCPU / 8 GB | EUR 8.99 incl. IPv4 (verified), about $10.4 (FX unverified) | 3-5 | 3.5-6 min | Over $10 after FX; listed "currently unavailable" when checked | 10 |
| - | GCP e2-micro free tier (1 GB RAM) | $0 | - | - | Only a sub-1B model fits: fails "non-trivial model". Rejected | 11 |
| - | AWS Free plan | $0 for up to 6 months ($100-200 credits) | - | - | Not durably free. Rejected | - |
| - | Cloudflare Workers AI (10,000 Neurons/day free) | $0 | - | - | Managed inference platform (ban list) and serverless (not preferred). Rejected | - |

Oracle A1 above the free allowance, for scale: 4 OCPU / 24 GB always-on adds 2 OCPU + 12 GB = $27.74/month at the lower rates, so it is out of the $10 cap.

## 7. Cost control and power (ADR-0004)

- **Meter:** `estimate = COST_FIXED_MONTHLY_USD + host_uptime_hours * COST_HOURLY_USD`. Host uptime comes from boot time (`/proc/uptime`, read-only mount), not process uptime, and is persisted every minute. Rates are config only (portability).
- **Profiles:**

| Setting | A (free) | B (paid CPU) | C (GPU spot) |
|---|---|---|---|
| `BUDGET_MONTHLY_USD` | 0 | 10 | 10 |
| `COST_HOURLY_USD` / `COST_FIXED_MONTHLY_USD` | 0 / 0 | 0.01 / 0 (set to the billed rate) | 0.28 / disk price |
| Warn / P1 cutoff / cap | any estimate > 0 = cap | 70% / 85% / 100% | 70% / 85% / 100% |
| Idle-cost target (NFR-7) | $0 | $7.30-9.57 (always-on) | disk + IP only |
| Cold-start limit (NFR-6) | 5 min after reboot (model load from disk) | same | 5 min from wake |
| Idle shutdown N (FR-27) | off (always-on) | off | 30 min |
| `HOST_MAX_UPTIME_H` (S2) | 0 (off) | 0 (off) | 12 |

- **What "cost cap" means on a $0 host:** expected spend is $0, so the cap is $0 and "reached" means any positive estimate. The meter only sees what the config says the host costs, so on A it trips only if someone moves the host to a billed shape and sets a rate. The real guards against accidental paid resources sit outside the service: keep the Oracle account Free Tier only (not upgraded to Pay As You Go, so it cannot be billed; second-hand, verify at sign-up) and set a provider budget alert. Both are runbook steps.
- **Behavior at cap (A1, human's answer):** refuse all new generation (P0 and P1) with `budget_cap_reached` (retry-after = start of next month); let running requests finish up to `REQUEST_TIMEOUT_S` (this is the NFR-8 allowance); persist `cap_state`; then run the `HostPower` action (sentinel -> host `systemctl poweroff`).
- **Cap stop vs NFR-10:** a cap stop is a deliberate power-off, not a crash. The container restart policy covers process crashes only. On boot with `cap_state` set for the current month and the estimate still at or above the cap, the service starts in capped mode (liveness up, readiness not ready, generation refused) and powers off again after `CAP_GRACE_MIN=15` minutes. Within that window the operator raises the cap with `lls budget set <usd>` (stored in SQLite, no redeploy).
- **Host-level ceiling (S2):** only in the stop-on-idle profile (C). At boot, a systemd unit schedules `shutdown -P +<HOST_MAX_UPTIME_H*60>`, independent of the service. On an always-on $0 host a ceiling would only take a free service offline, so it is off.
- **Idle timer (C only):** reset only by authenticated, admitted generation requests.

## 8. Security controls (from the threat model, S1-S10)

| ID | Control in the design | Where |
|---|---|---|
| S1 | `MAX_BODY_BYTES=1048576`; per-IP failed-auth throttle (10 failures/min -> 429 for 5 min, in memory); uvicorn `timeout_keep_alive=5`, `h11_max_incomplete_event_size` default, `limit_concurrency=64`; key never logged | `guard`, ADR-0003 |
| S2 | Host-uptime meter; idle reset by authenticated admitted requests only; host max-uptime power-off in the stop-on-idle profile, off when always-on | section 7, ADR-0004 |
| S3 | Engine on an `internal: true` compose network, no published port; cloud firewall and host iptables allow 443, and 80 for ACME (nothing listens on 80 except the seconds-long renewal); service runs non-root; no Docker socket mount; service mounts only data, sentinel dir, certs (read-only) | ADR-0001, ADR-0003 |
| S4 | certbot and engine images pinned by digest; TLS key 0600 on a host volume; expired or missing cert fails closed (no plaintext listener) | ADR-0003 |
| S5 | One admin key per reference app (runbook) | runbook |
| S6 | `/readyz` returns `ready` / `not_ready` plus `budget_warn: true/false` (FR-22 needs a readiness status); figures only in the P0 usage report | ADR-0004 |
| S7 | Retention fails closed; `PRAGMA secure_delete=ON` | `store` |
| S8 | Metadata fields length/charset limited; validation errors log code and field name only | `api` |
| S9 | Default `max_tokens` = tier cap when absent; `n > 1` rejected; quota settled on disconnect | `limits` |
| S10 | Not in M1 (key expiry); revoke covers it | rejected in ADR-0003 |

## 9. Portability (Gate 2 design requirement)

Provider- and platform-specific parts sit behind config or one thin interface each. The core (API, queue, auth, quotas, usage, retention) imports none of them.

| Seam | Mechanism | Moving providers means |
|---|---|---|
| Engine and model | `Engine` interface; `ENGINE_URL`, `ENGINE_IMAGE`, `MODEL_FILE`, `MODEL_NAME`, `ENGINE_SLOTS` | Change env; another engine = one adapter class |
| Deploy target and packaging | Provider-neutral `deploy/compose.yaml`; per-target folder `deploy/targets/<name>/` (cloud-init, firewall notes, compose override) | Add one target folder |
| Host power and idle | `HOST_POWER_ACTION=none\|sentinel:<path>`; host systemd units are plain Linux | Same units on any Linux VM |
| Cost-meter rates | `COST_HOURLY_USD`, `COST_FIXED_MONTHLY_USD`, `BUDGET_MONTHLY_USD` | Set the new rates |
| TLS and hostname | `TLS_MODE=ip-acme\|hostname-acme\|selfsigned\|off`, `TLS_HOSTNAME`, `TLS_CERT_FILE`, `TLS_KEY_FILE`; issuance in a host script, service only reads files | Change mode; add a hostname if one is found |

## 10. PRD interpretations and change requests

- **CR-1 (FR-27 idle shutdown):** no longer applies to the recommended option A (always-on is the cheapest way to meet the use case, which FR-27 allows). It applies again only if the human picks option C.
- **CR-2 (new, NFR-3 and NFR-4, and the TextAuditAI 60 s path in NFR-3/FR-17):** no option at $0 or within $10 always-on reaches 30 tok/s. Options: (a) accept CPU speed and restate NFR-3/NFR-4 as "measured at deploy and documented, generation at least 3 tok/s warm, moderator decision within 90 s, streaming time to first token within 30 s with a cached transcript"; TextAuditAI then needs its own timeout raised by its owner; (b) option C at about $10 with about 25-30 GPU hours per month, keeping NFR-3/NFR-4 while awake, with CR-1 back in force; (c) raise the cap for an always-on GPU. Recommend (a).
- **FR-22:** spend is driven by host uptime, not tokens; per-key cost in reports is allocated by generation time (all $0 on option A).
- **FR-3 with FR-5:** `stream: true` with `response_format: json_schema` is rejected with `unsupported_feature`.
- **FR-15:** CPU-profile P0 max wait is 300 s; it still caps the wait.
- **TLS:** no domain is needed (IP-address certificate). If the human later finds a domain on Cloudflare or Google Cloud, `TLS_MODE=hostname-acme` uses it with no code change.

## 11. Build plan

Order of work after Gate 2. Each step lands with tests that run on the Mac with the mock engine.

| # | Step | Owner | Done when |
|---|---|---|---|
| 1 | Skeleton, `config` (profiles), `.env.example`, error shape, `/healthz` `/readyz`, `MockEngine` | backend-engineer | Config validation tests pass |
| 2 | `store` with migrations and `secure_delete`; `auth`; `guard`; `lls keys` CLI | backend-engineer, security review | FR-9..12, S1 tests (body cap, throttle), 100 keys |
| 3 | Chat completions and models through the adapter; FR-7 limits, default `max_tokens`, `n`; reserved M2 fields; metadata charset; structured output | backend-engineer | FR-1..4, FR-6..8, FR-33, S8, S9 tests; OpenAI SDK client test |
| 4 | `scheduler`: slots, reserved P0 slot, P1 fairness, limits, warm-up rules, cancellation, timeouts | backend-engineer | NFR-1, NFR-2, NFR-5 load tests; P0 warm-up timeout returns `model_warming` |
| 5 | Quotas and usage; `/admin/usage`, `lls usage` | backend-engineer | FR-20, FR-21, FR-23 tests |
| 6 | Retention, sweeper, `lls content get/purge` | backend-engineer, security review | FR-24, FR-25, SM-7 canary test |
| 7 | `cost` meter (host uptime), stages, `$0` cap semantics, capped boot mode, `lls budget`; `power` action | backend-engineer | FR-22, NFR-8 tests with a fake clock |
| 8 | Streaming pass-through with usage | backend-engineer | FR-5 tests |
| 9 | `tlsreload` (verify `load_cert_chain` on a live context); Dockerfile (multi-arch); provider-neutral compose; `deploy/targets/oci-a1/`; systemd units (power path, cert timer, max-uptime for profile C); `deploy/RUNBOOK.md` (written, never run) | infra-engineer | Images build locally if Docker runs; L2-L5 scored; S3/S4 checklist |
| 10 | Replay harness for the three app shapes, mock and (human-run) deployed host; `llama-bench` step in runbook | backend-engineer | Passes against the mock |
| 11 | API reference, operator guide, invited-user onboarding (incl. CPU latency expectations) | docs-writer | FR-32 coverage |

**Notes for infra (runbook):** (1) Oracle sign-up in a home region with A1 capacity; keep the account Free Tier only; create a budget alert. (2) Security list: ingress 443 and 80 only; mirror in host iptables. (3) Pin a reserved or ephemeral public IP and note that a new IP needs a new certificate and new client base URLs. (4) No backup policy on the data volume. (5) **Check for existing domains before relying on the IP certificate:** Cloudflare dashboard -> Account home lists zones (Websites) and Domain Registration -> Manage Domains lists registered domains; Google Cloud console -> Network services -> Cloud DNS lists managed zones and Cloud Domains -> Registrations lists registered domains (read-only `gcloud dns managed-zones list` and `gcloud domains registrations list`, run by the human). Also check whether a domain was bought through Google Domains/Squarespace or Google Workspace. Any hit can switch `TLS_MODE` to `hostname-acme`.

## 12. M2 extension points (leave, do not build)

| Extension point | Enables in M2 |
|---|---|
| `scheduler.submit(job, identity, session_id)` plain async call | In-process agent runtime shares tier, queue, budget, usage |
| `session_id` on every `requests` row | Usage per agent loop |
| One feature gate rejecting `tools`, `tool_choice`, `role: tool` | Flip the gate; `--jinja` on; Qwen3 is tool-call trained |
| `Engine` interface and deploy-target folders | Move M2 agent loops (many calls) to a faster host by config |
| SQLite migrations | Session, memory, tool-audit tables |
| Tier table | Lower open-link tier |

M2 caution: at 3-5 tok/s, multi-call agent loops are slow; the seams above make a later GPU host a config change.

## 13. Price and fact sources (checked 2026-11-20)

| Fact | Source | Status |
|---|---|---|
| Oracle Always Free A1 = 1,500 OCPU-h + 9,000 GB-h (2 OCPU / 12 GB); 200 GB block; 10 TB egress; idle-reclaim rule (CPU, network and memory p95 < 20% over 7 days) | docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm | verified |
| Halving from 4 OCPU / 24 GB in mid-2026; PAYG treatment | linuxiac.com, infoq.com (news) | second-hand |
| A1 PAYG $0.01/OCPU-h, $0.0015/GB-h vs $0.013106 / $0.0019659 | oracle.com/cloud/compute/arm and oracle.com/cloud/iaas-paas (via search; price-list page returned 403) | conflicting, unverified |
| Hetzner CX23 EUR 5.99, CX33 EUR 8.99, CAX21 EUR 10.99, CAX31 EUR 21.49, incl. IPv4, excl. VAT | hetzner.com/cloud/cost-optimized | verified (EUR); FX unverified |
| GCP g2-standard-4 on-demand $0.7068/h; Spot about $0.28/h | cloud.google.com/products/compute/pricing/accelerator-optimized (via search) | on-demand verified; Spot partly |
| GCP free tier e2-micro, 30 GB standard PD, 1 GB egress; $300/90-day trial excludes GPUs | docs.cloud.google.com/free/docs/free-cloud-features | verified |
| GCP disk and external IP prices | cloud.google.com pricing pages (fetch truncated) | unverified |
| AWS Free plan: $100 + up to $100 credits, 6 months | aws.amazon.com/free | verified |
| Cloudflare Workers AI 10,000 Neurons/day free | developers.cloudflare.com/workers-ai/platform/pricing (via search) | verified via search |
| Let's Encrypt IP-address certificates GA 2026-01-15, 160-hour lifetime, http-01 or tls-alpn-01 only | letsencrypt.org/2026/01/15/6day-and-ip-general-availability, letsencrypt.org/2025/07/01/issuing-our-first-ip-address-certificate | verified |
| Qwen3-8B GGUF Q4_K_M 5.03 GB, Apache 2.0; Qwen3-4B-Instruct-2507 Q4_K_M 2.5 GB, Apache 2.0 | huggingface.co/Qwen/Qwen3-8B-GGUF, huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF | verified |
| CPU tok/s data points | Oracle/Ampere blogs and a community benchmark (via search) | second-hand; measure at deploy |

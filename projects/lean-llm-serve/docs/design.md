# lean-llm-serve - Design

Status: Proposed (every decision below is pending the human's answer on the ADRs). Traces to PRD v2.

## 1. Summary

One cloud GPU host runs two containers: the **service** (a small Python ASGI app) and the **inference engine** (llama.cpp `llama-server`). The service owns everything product-specific: auth, tiers, the priority queue, quotas, usage, retention, the cost guard and idle shutdown. The engine only generates tokens. One SQLite file holds keys, usage, metadata and P0 content. Locally on a Mac, the engine is replaced by an in-process mock, so the full test suite needs no GPU, no weights and no network.

```
client (OpenAI SDK) --HTTPS--> service (auth -> limits -> scheduler -> engine adapter) --HTTP localhost--> llama-server
                                   |                                                          (one model, 4 slots)
                                   +-- SQLite (keys, usage, metadata, P0 content, cost meter)
                                   +-- idle watcher -> sentinel file -> host systemd path unit -> poweroff
```

| ADR | Decision | Kind |
|---|---|---|
| [0001](adr/0001-serving-stack.md) | Hosting + engine + model + idle shutdown + budget numbers | full |
| [0002](adr/0002-queue-scheduling.md) | Priority queue and scheduling | full |
| [0003](adr/0003-auth.md) | API keys and TLS | full |
| [0004](adr/0004-cost-control.md) | Cost meter and behavior at cap | full |
| [0005](adr/0005-language-stack.md) | Language, stack and dependencies | full |
| [0006](adr/0006-api-shape-streaming.md) | OpenAI-compatible chat-completions, streaming | confirm |
| [0007](adr/0007-tiers-retention.md) | Two tiers by key, per-tier retention | confirm |

## 2. Components

All in one Python package `lean_llm_serve` (module names indicative).

| Module | Responsibility | PRD |
|---|---|---|
| `config` | Load env vars and an optional TOML file (stdlib `tomllib`) for the tier table. Validate at startup. | FR-19, FR-28 |
| `api` | Starlette routes: `/v1/chat/completions`, `/v1/models`, `/healthz`, `/readyz`, `/admin/usage`. Request validation, OpenAI error shape. | FR-1..8, FR-23, FR-26 |
| `auth` | Bearer key lookup (SHA-256 hash) with a 30 s cache. Resolves key -> identity, tier, quota overrides. | FR-9..12 |
| `limits` | Token limits (FR-7), per-key requests/min (in-memory sliding window), tokens/day (reserve then settle, persisted). | FR-7, FR-21 |
| `scheduler` | Two-level queue, slot pool, P0 reserved slot, P1 per-key fairness, depth and wait limits, cancellation. Callable in-process. | FR-13..18 |
| `engine` | `Engine` interface with two implementations: `LlamaCppEngine` (httpx to the engine's OpenAI-compatible API) and `MockEngine` (deterministic, configurable latency, schema-valid JSON). | FR-1, FR-3, FR-5, FR-29 |
| `structured` | `jsonschema` validation of the final output when `response_format` is `json_schema`; on failure return `structured_output_failed`. | FR-3 |
| `store` | SQLite (WAL) access, schema migrations by `PRAGMA user_version`, retention sweeper (hourly). | FR-20, FR-24, FR-25 |
| `cost` | Awake-time meter, budget stages, readiness status. | FR-22, FR-23, NFR-8 |
| `idle` | Idle watcher; on N idle minutes or budget cap, flush and run the configured idle action. | FR-27 |
| `cli` | `lls keys create/list/set/revoke`, `lls content get/purge`, `lls usage`. Runs against the same SQLite file (on the host via `docker compose exec`). | FR-11, FR-23, FR-25 |

### Request path (`POST /v1/chat/completions`)

1. Auth -> 401/403. 2. Validate body; reject reserved M2 fields (`tools`, `tool_choice`, `role: tool`, `functions`) with `unsupported_feature`; record `session_id`/`user`-style metadata (FR-33). 3. Count input tokens (engine `/tokenize`; mock: chars/4) and check FR-7 limits. 4. Budget stage check (ADR-0004). 5. Quota check and token reservation (`prompt + max_tokens`). 6. Readiness: if the model is loading, P0 enters the queue, P1 gets `model_warming` + retry-after. 7. Scheduler admission (depth) -> wait for slot (wait limit). 8. Engine call with the remaining total-time budget (FR-17); client disconnect cancels the engine call (FR-16). 9. Validate structured output. 10. Settle usage, write metadata (all tiers) and content (P0 only), return response with `x-lls-tier` and `x-lls-queue-wait-ms` headers (PRD section 9).

## 3. Scheduling details (ADR-0002)

- **Slots:** `ENGINE_SLOTS=4` (same as llama-server `--parallel 4`). The service never sends more than that, so ordering is decided by the service, not the engine.
- **P0:** FIFO. May use all slots. Max depth 50, max wait 45 s (retry-after 5 s).
- **P0 reserved slot:** P1 may hold at most `P1_MAX_SLOTS=3` slots, so a new P0 request starts at once unless 4 P0 requests are already running. This makes NFR-2 and NFR-4 easier than "wait for a slot to free".
- **P1:** starts only when the P0 queue is empty and a P1-eligible slot is free. Pick the oldest queued P1 request whose key has fewer than `P1_MAX_INFLIGHT_PER_KEY=1` running. FIFO is aging (oldest first); the per-key cap is fairness. Never promoted into or ahead of P0.
- **P1 limits:** max depth 20 (queue full -> `queue_full`), max wait 30 s (-> `queue_wait_timeout`).
- **Retry-after (P1):** `clamp(ceil((queued_p0 + queued_p1_ahead + 1) * avg_gen_s / slots), 5, 120)` seconds, where `avg_gen_s` is a moving average of recent generation time (default 20 s before data exists).
- **Total time:** default `REQUEST_TIMEOUT_S=120`; a client may lower it via the `x-lls-timeout-s` header or the SDK timeout. Queue wait counts against it.
- **No preemption** of running requests (FR-18).
- **Crash:** queue is in memory; on restart, clients see a connection error or 5xx and retry (NFR-10). Usage is written per request, so nothing past the last completed request is lost.

## 4. Data model (SQLite, one file at `DATA_DIR/lls.db`)

| Table | Content | Retention |
|---|---|---|
| `keys` | id, name, tier, sha256 hash, prefix (first 8 chars for display), quota overrides, created, revoked_at | until deleted |
| `requests` | id, ts, key_id, tier, model, session_id, input/output tokens, queue_ms, gen_ms, outcome code | 30 d all tiers |
| `content` | request_id, messages JSON, completion | P0 only, 30 d; P1 never written |
| `usage_daily` | key_id, day, requests, tokens (for tokens/day quota and reports) | 400 d (small; reports by month) |
| `meter` | month, awake_seconds, boots | kept |

Retention values come from the tier table, so a later tier or a change of period is configuration only. Logs never contain message bodies or keys for any tier; P0 content exists only in `content`.

## 5. Model sizing (ADR-0001 option A)

- **Model:** Qwen3-30B-A3B-Instruct-2507 (Apache 2.0), GGUF Q4_K_M, about 18.6 GB. MoE with about 3.3B active parameters, so it is fast on a 24 GB L4 while being much stronger than a dense 7-8B model on instruction following and JSON. Native long context and tool-call training (M2).
- **VRAM:** 24 GB L4 = about 18.6 GB weights + about 3.2 GB KV cache (4 slots x 8k tokens, f16 KV) + overhead. M2 can move to 2 x 16k slots or q8_0 KV for longer contexts.
- **Throughput:** expected 50-80 output tok/s single stream on L4 (estimate from memory bandwidth and active size; verify with the replay harness). NFR-3 needs 30.
- **Engine flags:** `--parallel 4 --ctx-size 32768 --jinja --n-gpu-layers 999 --host 127.0.0.1` (only the service is exposed).
- **Weights:** downloaded on the cloud host into a host volume (`MODEL_DIR`, default `~/.cache/lean-llm-serve/models/`). About 18.6 GB, so it needs the human's approval under the 2 GB download rule; this is part of the ADR-0001 decision. Never in the repository; never on the Mac.
- **Alternatives:** gpt-oss-20b (Apache 2.0, about 13 GB, very fast, but emits reasoning tokens that add latency and need handling); Qwen3-8B dense Q4 (about 5 GB, fits anything, weaker on exact-quote edits). Switching is a config change (`MODEL_FILE`, `MODEL_NAME`).

### Engine comparison

| Engine | Structured output | Streaming | Cancel on disconnect | Image size | Cold start | Notes |
|---|---|---|---|---|---|---|
| **llama.cpp server** (recommended) | `response_format` json_schema via grammar | yes, SSE | yes | about 2-3 GB (CUDA) | load GGUF via mmap | Single binary; fixed parallel slots map cleanly to our scheduler. |
| vLLM | json_schema via xgrammar | yes | yes | about 8-10 GB | slower (CUDA graph capture, compile) | Best at high concurrency, which M1 does not have. Swappable later through the same HTTP adapter. |
| Ollama | `format` / json_schema | yes | yes | about 1-4 GB | auto load/unload | Adds a model-manager layer and its own keep-alive semantics; no benefit over llama.cpp here. |

Because the adapter speaks the OpenAI-compatible HTTP API, engine lock-in is low.

## 6. Cost estimates per hosting option

Assumptions: on-demand list prices as last known (USD, verify on the provider page before deploying); "awake hours" include the 30-minute idle tail and boot. Profiles: Light 40 h/month, Typical 90 h, Heavy 240 h, Always-on 730 h.

| Option | Hourly | Fixed/month (idle) | Light | Typical | Heavy | Always-on |
|---|---|---|---|---|---|---|
| A: AWS EC2 g6.xlarge (L4 24 GB) | $0.805 | about $15 (80 GB gp3 $6.40, +125 MB/s throughput $5, Elastic IP $3.65) | $47 | $87 | $208 | $603 |
| B: RunPod GPU pod (L4 24 GB) | about $0.44 | about $16 (80 GB stopped-pod volume) | $34 | $56 | $122 | $337 |
| C: Hetzner GEX44 (RTX 4000 SFF Ada 20 GB) | flat | about $200 (plus one-time about $85 setup) | $200 | $200 | $200 | $200 |
| D: Modal serverless (L4) | about $0.90 incl. CPU/RAM | about $1 (volume) minus $30 monthly credit | $7 | $52 | $187 | n/a |

### Proposed budget (for option A; ADR-0001 and ADR-0004)

| Setting | Proposed | Env var |
|---|---|---|
| Monthly hard cap | $150 | `BUDGET_MONTHLY_USD` |
| Warn threshold | 70% ($105): status in readiness and usage report only | `BUDGET_WARN_PCT` |
| P1 cutoff | 85% ($127.50): invited requests get `budget_cap_reached` | `BUDGET_P1_CUTOFF_PCT` |
| Behavior at cap | 100%: all generation refused with `budget_cap_reached` (retry-after = start of next month), then idle action runs at once so billing stops | `BUDGET_AT_CAP=stop` |
| Idle-cost target (NFR-7) | at most $20/month | - |
| Cold-start limit (NFR-6) | at most 5 min from wake command to ready | - |
| Idle shutdown N | 30 min | `IDLE_SHUTDOWN_MINUTES` (0 = off) |

The operator lifts a cap mid-month by changing `BUDGET_MONTHLY_USD` and restarting the service container (no redeploy). The runbook also tells the human to set a provider-side budget alert as a backstop.

## 7. Idle shutdown and wake (ADR-0001; PRD change request on FR-27)

- **Shutdown:** the idle watcher fires when nothing is queued or running and no request arrived for N minutes. It flushes the store and runs `IDLE_ACTION`: `none` (local default, log only) or `sentinel:<path>` (writes a file on a host-mounted path). On the host, a systemd `.path` unit watching that file runs `systemctl poweroff`; the instance's shutdown behavior is "stop", so only disk and IP are billed. No cloud credentials on the host, no extra process.
- **Wake:** by hand (one runbook command or the provider console/mobile app) or by an optional provider-side start schedule (for example weekdays 08:00). There is no always-on wake component, per the human's guidance that the lean footprint wins.
- **Consequences (accepted weaker idle behavior):** while the host is stopped, requests fail at the connection level (no HTTP error body or retry-after). After wake, during model load (about 2-4 min), `/readyz` is not ready, P0 waits within its limit and P1 gets `model_warming` with retry-after. Rate-limit windows and the queue are in memory and are lost at shutdown; nothing is in flight at an idle shutdown by definition, but a budget-cap shutdown may cut running requests.
- **Boot:** systemd starts Docker Compose (`restart: unless-stopped` also gives the 2-minute crash restart, NFR-10). A one-shot ACME container renews the TLS certificate if needed, then exits (ADR-0003).

## 8. M2 extension points (leave, do not build)

| Extension point | Left now | Enables in M2 |
|---|---|---|
| `scheduler.submit(job, identity, session_id)` is a plain async call; HTTP is just one caller | yes | An in-process agent runtime shares tier, queue, budget and usage with HTTP traffic. |
| `session_id` stored on every `requests` row | yes | Usage and cost attributed per session or agent loop. |
| Single feature gate that rejects `tools`, `tool_choice`, `role: tool` | yes | M2 flips the gate and passes tool fields through to the engine (`--jinja` already on; model is tool-call trained). |
| `Engine` interface (`chat`, `chat_stream`, `tokenize`) | yes | A second engine or model behind the same scheduler. |
| SQLite migrations by `user_version` | yes | Session, memory and tool-audit tables added without a new datastore. |
| Tier table in config | yes | Lower open-link tier (FR-19). |
| Not left: vector store, MCP client, tool sandbox, session store | - | Built only after an approved M2 PRD. |

## 9. Local development and tests (Mac, no GPU)

- `python3 -m venv projects/lean-llm-serve/.venv`, then `.venv/bin/pip install -e .[dev]`. No system-wide installs.
- `ENGINE=mock` (default in `.env.example`) uses `MockEngine`; `LlamaCppEngine` is tested with `httpx.MockTransport`, so no second process and no network.
- Load tests for NFR-1, NFR-2, NFR-5 and NFR-11 run in-process against the mock with configurable latency.
- Optional smoke test with a real engine: the official llama.cpp CPU Docker image and a model under 2 GB, only if Docker is already running. Never required for the gate.

## 10. PRD interpretations

- **FR-22:** on the recommended hosting, spend is driven by awake time, not tokens. The guard estimates `fixed + awake_hours * hourly_rate`; per-key cost in reports is an allocation by generation time.
- **FR-3 with FR-5:** once streamed bytes are sent, invalid JSON cannot be withdrawn. `stream: true` together with `response_format: json_schema` is rejected with `unsupported_feature` in M1 (documented).
- **FR-15:** P0 max wait 45 s is kept as a cap. TextAuditAI's 60 s budget is met through the P0 reserved slot plus the client's own shorter timeout (FR-17).
- **TLS:** HTTPS needs an operator-owned DNS name pointing at the host's static IP; this is a runbook prerequisite.
- **FR-27:** see section 7 and the change request raised with ADR-0001.

## 11. Build plan

Order of work after Gate 2. Each step lands with tests that run on the Mac with the mock engine.

| # | Step | Owner | Done when |
|---|---|---|---|
| 1 | Package skeleton, `config`, `.env.example`, error shape, `/healthz` `/readyz`, `MockEngine` | backend-engineer | App starts locally; config validation tests pass |
| 2 | `store` with migrations; `auth`; `lls keys` CLI | backend-engineer, security review | FR-9..12 tests incl. revocation within 60 s and 100 keys |
| 3 | `/v1/chat/completions` and `/v1/models` through the engine adapter; FR-7 limits; reserved M2 fields; structured output validation | backend-engineer | FR-1..4, FR-6..8, FR-33 tests; OpenAI SDK client test against the mock |
| 4 | `scheduler` with slots, reserved P0 slot, P1 fairness, depth and wait limits, cancellation, timeouts | backend-engineer | NFR-1, NFR-2, NFR-5 load tests; SM-3 |
| 5 | Quotas and usage recording; `/admin/usage` and `lls usage` | backend-engineer | FR-20, FR-21, FR-23 tests |
| 6 | Retention: P0 content, sweeper, `lls content get/purge` | backend-engineer, security review | FR-24, FR-25, SM-7 test (no P1 text in any log or store) |
| 7 | `cost` meter and budget stages; `idle` watcher and idle action | backend-engineer | FR-22, NFR-8 tests with a fake clock |
| 8 | Streaming (SSE pass-through with usage) | backend-engineer | FR-5 tests; stream + json_schema rejected |
| 9 | Dockerfile, compose (service + llama-server), systemd units, ACME one-shot, provider script, `deploy/RUNBOOK.md` (written, never run) | infra-engineer | Image builds locally if Docker is running; leanness L2-L5 scored |
| 10 | Replay harness for the three app shapes (SM-1, SM-2), runnable against the mock and, by the human, against the deployed host | backend-engineer | Passes against the mock |
| 11 | API reference, operator guide, invited-user onboarding guide | docs-writer | FR-32 coverage check |

Security-engineer reviews steps 2, 3 (error bodies), 6 and 9 (TLS, exposed ports). QA runs the quality gate after each step.

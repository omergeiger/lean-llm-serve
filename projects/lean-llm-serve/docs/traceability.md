# Requirements traceability

One row per requirement in `docs/prd.md` (FR-1 to FR-34, NFR-1 to NFR-13, SM-1 to SM-7). Paths are under `projects/lean-llm-serve/`. Status values: `tested` (an automated test asserts it), `runbook check` (shown only by a live deploy; the step is in `deploy/RUNBOOK.md`), or `untested: <reason>`. Where a test covers only part of a requirement the note says so. All tests run on the mock engine, with no network.

Run everything with `.venv/bin/python -m pytest`; the live-server check is `tests/smoke.sh`.

## Functional requirements

| ID | Short name | Verified by | Status |
|---|---|---|---|
| FR-1 | Chat completions endpoint | `tests/integration/test_chat_api.py`, `tests/smoke.sh` | tested |
| FR-2 | `temperature`, `top_p`, unsupported fields | `tests/integration/test_chat_api.py`, `tests/integration/test_limits_api.py` | tested |
| FR-3 | Structured output (`json_schema`) | `tests/integration/test_limits_api.py`, `tests/unit/test_structured_pattern.py`, `tests/replay/test_audit_shape.py` | tested |
| FR-4 | Stock-client compatibility | `tests/replay/test_audit_shape.py`, `tests/replay/test_debate_shape.py`, `tests/replay/test_tutor_shape.py` | untested: the replay tests send OpenAI-shaped requests with httpx; no test uses the OpenAI client library itself (shape and field coverage only) |
| FR-5 | Streaming (SSE, final usage) | `tests/integration/test_chat_api.py`, `tests/integration/test_stream_drop.py`, `tests/smoke.sh` | tested |
| FR-6 | `GET /v1/models` with context length | `tests/integration/test_chat_api.py`, `tests/integration/test_limits_api.py` | tested |
| FR-7 | Input and output token limits per tier | `tests/unit/test_limits.py`, `tests/integration/test_limits_api.py` | tested |
| FR-8 | One error shape, all codes, retry-after | `tests/unit/test_errors.py`, `tests/integration/test_chat_api.py` | tested |
| FR-9 | Bearer auth on every endpoint except health | `tests/integration/test_auth_api.py`, `tests/smoke.sh` | tested |
| FR-10 | Tier from the key only | `tests/integration/test_auth_api.py`, `tests/unit/test_auth.py` | tested |
| FR-11 | Create, list, set, revoke keys; revoke in 60 s; secret shown once | `tests/unit/test_auth.py`, `tests/unit/test_cli.py` | tested (revoke bound is the 30 s lookup cache, asserted below 60 s) |
| FR-12 | Maximum invited keys | `tests/unit/test_auth.py`, `tests/unit/test_cli.py`, `tests/unit/test_config.py` | tested |
| FR-13 | P0 before P1, FIFO among P0 | `tests/unit/test_scheduler.py`, `tests/replay/test_debate_shape.py` | tested |
| FR-14 | P1 on spare capacity, aging and fairness | `tests/unit/test_scheduler.py`, `tests/replay/test_debate_shape.py` | tested |
| FR-15 | Queue depth and wait per tier | `tests/unit/test_scheduler.py`, `tests/integration/test_scheduling_api.py` | tested |
| FR-16 | Client disconnect frees capacity | `tests/integration/test_scheduling_api.py`, `tests/integration/test_stream_drop.py` | tested |
| FR-17 | Total time limit, client may only shorten | `tests/integration/test_chat_api.py`, `tests/integration/test_scheduling_api.py` | tested |
| FR-18 | No preemption of running requests | `tests/unit/test_scheduler.py` (`test_fr18_p0_burst_never_interrupts_running_requests`; `test_close_fails_queued_with_retry_after_refuses_new_and_leaves_running`) | tested |
| FR-19 | Tiers in configuration, P0 and P1 only | `tests/unit/test_config.py`, `tests/unit/test_retention.py` | untested: tiers are a fixed P0/P1 pair with per-tier settings; no test adds a third tier (reserved for later) |
| FR-20 | Per-key usage records that survive restart | `tests/integration/test_usage_api.py`, `tests/unit/test_store.py` | tested |
| FR-21 | Quotas, P1 wake limits, GPU-seconds | `tests/unit/test_limits.py`, `tests/integration/test_limits_api.py`, `tests/unit/test_wake_limits.py`, `tests/integration/test_warming_api.py` | tested |
| FR-22 | Two-layer budget, stages 70/85/100, cap behavior | `tests/unit/test_cost.py`, `tests/unit/test_cap_lifecycle.py`, `tests/integration/test_budget_api.py`; layer 1 (RunPod prepaid cap) in RUNBOOK section 0 and 9 | tested (service meter); runbook check (external cap) |
| FR-23 | Usage report as JSON with budget figures | `tests/integration/test_usage_api.py`, `tests/unit/test_cost.py` | tested |
| FR-24 | Retention per tier, automatic deletion | `tests/unit/test_retention.py`, `tests/integration/test_content_api.py`, `tests/integration/test_retention_canary.py` | tested |
| FR-25 | Look up and purge P0 content | `tests/unit/test_cli_content.py` | tested |
| FR-26 | Liveness, readiness, warming behavior | `tests/integration/test_chat_api.py`, `tests/integration/test_warming_api.py`, `tests/unit/test_host_lifecycle.py` | tested |
| FR-27 | Idle shutdown, maximum awake time, wake on demand | `tests/unit/test_host_lifecycle.py`, `tests/unit/test_wake_limits.py`; real pod in RUNBOOK section 8 first-wake checks | tested (mock host); runbook check (real provider) |
| FR-28 | All configuration in env, listed in `.env.example` | `tests/unit/test_config.py` (`test_env_example_lists_every_config_key_with_no_values`) | tested |
| FR-29 | Runs and tests on a GPU-less Mac with the mock engine | the whole `tests/` tree, `tests/smoke.sh` | tested |
| FR-30 | Weights never in the repo; cache path configurable | `.gitignore` (`*.gguf`), default in `.env.example` | tested (`tests/unit/test_repo_hygiene.py`: no weight files in the tree, model cache outside the repo) |
| FR-31 | Packaging and human-run runbook | `deploy/Dockerfile`, `deploy/compose.yaml`, `deploy/targets/`, `deploy/RUNBOOK.md` | runbook check (artifacts are written, never applied; not built or run by tests) |
| FR-32 | User-facing docs | `docs/api.md`, `docs/operator-guide.md`, `docs/onboarding.md` | untested: documents; checked by review against `src/` |
| FR-33 | Tool fields rejected; `session_id` accepted | `tests/integration/test_limits_api.py` (`test_m2_fields_session_id_charset_and_n`) | tested (rejection and charset); `session_id` accepted, validated, not stored in M1 (PRD erratum E-1) |
| FR-34 | Budget emails per stage, retried, never blocking | `tests/unit/test_alerts.py`; real SMTP path in RUNBOOK section 8 step 6 (`lls alerts test`) | tested (mock sender and local stub); runbook check (real SMTP) |

## Non-functional requirements

| ID | Short name | Verified by | Status |
|---|---|---|---|
| NFR-1 | Overhead at most 50 ms p95 at 20 concurrent | `tests/load/test_overhead.py` | tested |
| NFR-2 | P0 starts before older queued P1 | `tests/unit/test_scheduler.py`, `tests/replay/test_debate_shape.py` | tested (`tests/load/test_priority_load.py` queues 50 P1 requests over 20 trials) |
| NFR-3 | At least 30 output tokens per second warm | RUNBOOK section 8 step 8 (llama-bench and end-to-end) | runbook check |
| NFR-4 | Moderator decision in 10 s, first token in 2 s | RUNBOOK section 8 step 8 | runbook check |
| NFR-5 | 4 in flight, 100 queued, 10 minutes sustained | `tests/load/test_sustained_load.py` (`test_sustained_100_queued_4_in_flight_no_errors_no_memory_growth`; duration set by `LLS_LOAD_SECONDS`, default 20, run with 600 for the 10-minute claim); `tests/integration/test_scheduling_api.py` (`test_many_queued_requests_all_complete_nfr5_smoke`) | tested (the 600 s run is a manual run of the same test) |
| NFR-6 | Cold start within 5 minutes | `tests/unit/test_host_lifecycle.py` (timeout and warming behavior); timing in RUNBOOK section 8 step 8 | runbook check (timing); tested (never hangs past its timeout) |
| NFR-7 | Idle cost at most $2 a month | RUNBOOK section 0; fixed cost in `tests/unit/test_cost.py` | runbook check |
| NFR-8 | Spend never passes the cap | `tests/unit/test_cost.py`, `tests/unit/test_cap_lifecycle.py`; layer 1 in RUNBOOK section 0 | tested (service meter); runbook check (external layer) |
| NFR-9 | One process per host, no extra services | `deploy/targets/oci-a1-gateway/compose.yaml`, `deploy/targets/runpod-engine/` | runbook check |
| NFR-10 | Restart within 2 minutes; queued requests fail retriably | `tests/integration/test_crash_recovery.py` (`test_sigkill_clients_get_transport_error_and_restart_recovers`, `test_sigterm_fails_queued_requests_with_retry_after_and_drains_running`); `restart: unless-stopped` in `deploy/targets/oci-a1-gateway/compose.yaml`; RUNBOOK section 9 | tested (crash and restart behavior); runbook check (the 2-minute automatic restart) |
| NFR-11 | 100 keys, no code change | `tests/unit/test_auth.py` (`test_hundred_keys_each_resolve_to_themselves`), `tests/load/test_overhead.py` | tested |
| NFR-12 | Suite runs in 5 minutes or less | the whole `tests/` tree | measured: full suite 522 tests in about 14 s with the mock engine (no test asserts the time) |
| NFR-13 | No secrets in repo, logs, content or errors | `tests/integration/test_auth_api.py` (`test_key_never_appears_in_responses_or_logs`), `tests/unit/test_secret_file.py`, `tests/unit/test_tlsreload.py`, `tests/unit/test_runpod.py`, `tests/unit/test_alerts.py` | tested (logs and responses); repository-wide token-shape and `.env` scan in `tests/unit/test_repo_hygiene.py` and the quality gate |

## Success metrics

| ID | Short name | Verified by | Status |
|---|---|---|---|
| SM-1 | Schema-valid responses for each reference shape over 50 runs | `tests/replay/test_audit_shape.py`, `tests/replay/test_debate_shape.py`, `tests/replay/test_tutor_shape.py` (mock engine) | untested: the 50-run check on the deployed service needs a live engine; replay tests cover the request shapes locally |
| SM-2 | Audit-shaped requests in 60 s, 80 percent valid edits | `tests/replay/test_audit_shape.py` (shape and usage only) | untested: needs the deployed engine and an edit-validation reimplementation; not built |
| SM-3 | Local priority load test, P0 always first, none lost | `tests/unit/test_scheduler.py`, `tests/replay/test_debate_shape.py`, `tests/integration/test_scheduling_api.py` | tested |
| SM-4 | First-month spend within cap, idle cost within target | RUNBOOK sections 0 and 9 (compare `lls budget show` with the RunPod balance) | runbook check |
| SM-5 | Onboard in 10 minutes, revoke in 1 minute | `tests/unit/test_cli.py`, `tests/unit/test_auth.py` (no redeploy needed); timing by the operator with `docs/operator-guide.md` | runbook check |
| SM-6 | First deploy in 60 minutes, clean teardown | RUNBOOK sections 8 and 11 | runbook check |
| SM-7 | No P1 text in any log or store; expired data gone | `tests/integration/test_retention_canary.py`, `tests/integration/test_content_api.py`, `tests/unit/test_retention.py` | tested |

## Known gaps between requirements and code

- FR-33: a client `session_id` is validated and handed to the scheduler but not stored (no column). Recorded as PRD erratum E-1 (accepted, validated, not stored in M1); `docs/api.md` agrees.
- FR-11: the PRD bound is 60 seconds; the implementation refuses a revoked key within 30 seconds (lookup cache of 30 s).
- NFR-2 and SM-1/SM-2 are only partly exercised locally, as listed above.

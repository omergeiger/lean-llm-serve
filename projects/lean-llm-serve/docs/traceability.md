# Requirements traceability

One row per requirement in `docs/prd.md` (FR-1 to FR-53, NFR-1 to NFR-20, SM-1 to SM-10). Paths are under `projects/lean-llm-serve/`. Status values: `tested` (an automated test asserts it), `runbook check` (shown only by a live deploy; the step is in `deploy/RUNBOOK.md`), or `untested: <reason>`. Where a test covers only part of a requirement the note says so. All tests run on the mock engine, with no network. Web chat page rows (M1.5) also use `tests/ui/*.test.mjs` (Node's built-in test runner, run from `tests/unit/test_ui_js.py`) and the manual browser checklist `docs/ui-manual-checklist.md` (status `manual checklist`: a human runbook step at first deploy of M1.5, not blocking Release-ready).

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
| FR-35 | Chat page at one https address, static files without a key | `tests/integration/test_ui_static.py` (`test_get_head_and_304`, `test_other_paths_keep_the_m1_json_404`, `test_static_requests_leave_throttle_and_quota_state_unchanged`), `tests/integration/test_ui_live.py` (`test_sm8_local_page_tier_header_and_a_streamed_answer`) | tested; manual checklist (real browsers and the IP-address certificate, PRD A-11) |
| FR-36 | Key in a masked field, page memory only, Forget key, ask again on 401 | `tests/ui/api.test.mjs`, `tests/unit/test_ui_assets.py` (`test_html_attributes_the_design_requires`, `test_every_form_posts_so_a_key_can_never_reach_a_url`, `test_every_fetch_in_api_sets_the_four_options`, `test_page_reads_the_p0_days_and_drops_the_key_on_pagehide`, `test_no_forbidden_api`, `test_secret_scan_pattern_clean`) | tested (source scans and module tests); manual checklist (browser storage, password manager, back/forward restore) |
| FR-37 | Ordinary API client, no private route, no tool or session fields | `tests/ui/api.test.mjs`, `tests/integration/test_ui_static.py` (`test_static_requests_leave_throttle_and_quota_state_unchanged`), `tests/integration/test_ui_live.py` | tested |
| FR-38 | Send button and Enter rules, full conversation sent | `tests/ui/conversation.test.mjs`, `tests/ui/api.test.mjs` | tested (message building); manual checklist (Enter versus touch behavior) |
| FR-39 | Streaming display and the length-limit note | `tests/ui/sse.test.mjs`, `tests/integration/test_ui_live.py` (`test_sm8_local_page_tier_header_and_a_streamed_answer`) | tested (parser and live stream); manual checklist (display) |
| FR-40 | Stop cancels and frees capacity, one request in flight | `tests/integration/test_ui_live.py` (`test_sm10_stop_while_running_frees_the_slot`, `test_sm10_stop_while_queued_frees_the_queue_place`), `tests/ui/conversation.test.mjs` (stopped versus failed turns) | tested (local); manual checklist (UI control, GPU-side stop is best effort) |
| FR-41 | New chat; nothing stored for the UI | `tests/integration/test_ui_live.py` (`test_sm9_ui_session_leaves_the_same_rows_and_no_p1_text`), `tests/unit/test_ui_assets.py` (`test_no_forbidden_api`) | tested; manual checklist (no history after reload) |
| FR-42 | Plain-language errors, kept message, retry, "continue with recent turns only" | `tests/ui/errors.test.mjs`, `tests/ui/trim.test.mjs`, `tests/unit/test_ui_js.py` (`test_every_server_error_code_has_a_ui_message`), `tests/unit/test_limits.py` (message contract) | tested; manual checklist (controls) |
| FR-43 | Model name, readiness, waiting status, auto-retry only while waking | `tests/ui/retry.test.mjs`, `tests/ui/api.test.mjs` | tested (retry rule and fetches); manual checklist (waiting and countdown display, cold start) |
| FR-44 | Safe markdown subset, no HTML, links never followed | `tests/ui/markdown.test.mjs`, `tests/ui/markdown_invariants.test.mjs`, `tests/unit/test_ui_assets.py` (`test_links_open_safely_and_page_sets_no_cookie_or_title`) | tested; manual checklist (rendering in browsers) |
| FR-45 | Own-origin assets, no external service | `tests/unit/test_ui_assets.py` (`test_no_absolute_external_url`, `test_index_html_has_no_inline_script_or_style_and_root_relative_urls`), `tests/integration/test_ui_static.py` (`test_header_constants_are_the_design_values`) | tested; manual checklist (network panel) |
| FR-46 | Tier from `x-lls-tier`; matching data notice with configured P0 days | `tests/integration/test_ui_static.py` (`test_models_returns_the_tier_header`, `test_p0_days_substituted_and_etag_follows`), `tests/ui/errors.test.mjs` (notice cases), `tests/integration/test_ui_live.py` (`test_sm9_p0_completed_turn_is_stored_with_its_message_list_and_a_stopped_one_is_not`) | tested |
| FR-47 | Copy control | `src/lean_llm_serve/ui/static/app.mjs` (Copy button) | untested: no automated test; the clipboard call is browser-only; manual checklist |
| FR-48 | Regenerate | `tests/ui/conversation.test.mjs` | tested (conversation logic); manual checklist (control) |
| FR-49 | Leave-page confirmation | `src/lean_llm_serve/ui/static/app.mjs` (`beforeunload` handler) | untested: no automated test; `beforeunload` is browser-only (iOS best effort); manual checklist |
| FR-50 | UI behavior covered by automated tests plus a written manual checklist | `tests/unit/test_ui_js.py`, `tests/ui/`, `tests/unit/test_ui_assets.py`, `tests/integration/test_ui_static.py`, `tests/integration/test_ui_live.py`, `docs/ui-manual-checklist.md` | tested; manual checklist (human step at first M1.5 deploy, not blocking) |
| FR-51 | UI sections in onboarding and operator guide | `docs/onboarding.md`, `docs/operator-guide.md`, `docs/api.md` (`x-lls-tier`, `/chat`) | untested: documents; checked by review against `src/` |
| FR-52 | M1 API unchanged; only `x-lls-tier` added; UI headers on UI routes only | `tests/integration/test_ui_static.py` (`test_m1_api_responses_carry_none_of_the_ui_headers`, `test_other_paths_keep_the_m1_json_404`, `test_ui_disabled_removes_the_routes`), the whole M1 suite unchanged | tested |
| FR-53 | Hebrew and right-to-left text | `tests/ui/markdown.test.mjs` (`dir` on blocks), `tests/unit/test_ui_assets.py` (`test_html_attributes_the_design_requires`) | tested (attributes); manual checklist (display) |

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
| NFR-14 | UI adds no host, process, store or external service | `src/lean_llm_serve/ui/serve.py` (routes in the existing gateway), `tests/integration/test_ui_live.py` (`test_sm9_ui_session_leaves_the_same_rows_and_no_p1_text`) | tested (no extra store rows); untested: no test asserts the absence of a new process or dependency (`pyproject.toml` and `deploy/` unchanged by review) |
| NFR-15 | UI size at most 100 KB | `tests/unit/test_ui_assets.py` (`test_total_size_within_nfr_15`) | tested |
| NFR-16 | Page ready within 1 s locally, 3 s deployed | `tests/integration/test_ui_live.py` (`test_sm8_local_page_tier_header_and_a_streamed_answer`, serves the page; no timing assertion), `docs/ui-manual-checklist.md` section 8 | untested: no automated timing check; manual checklist (deployed timing, human step) |
| NFR-17 | Chunks shown within 100 ms; stays responsive | `src/lean_llm_serve/ui/static/app.mjs` (`RENDER_MS` throttle), `tests/ui/sse.test.mjs`, `tests/ui/markdown_invariants.test.mjs` (adversarial input parses under 200 ms) | untested: no automated display-latency test (needs a browser); manual checklist |
| NFR-18 | Chrome, Firefox, Safari, iOS Safari, Android Chrome; usable from 360 px | `docs/ui-manual-checklist.md` section 6 | manual checklist (cannot be automated here) |
| NFR-19 | Keyboard use, labels, focus, announced status | `tests/unit/test_ui_assets.py` (`test_html_attributes_the_design_requires`), `docs/ui-manual-checklist.md` section 7 | tested (markup attributes); manual checklist (keyboard and screen reader) |
| NFR-20 | Page hardening headers on UI responses only, no cookies | `tests/integration/test_ui_static.py` (`test_header_constants_are_the_design_values`, `test_get_head_and_304`, `test_m1_api_responses_carry_none_of_the_ui_headers`) | tested |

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
| SM-8 | Invited user gets a streamed answer within 3 minutes | `tests/integration/test_ui_live.py` (`test_sm8_local_page_tier_header_and_a_streamed_answer`, local with the mock engine), `docs/ui-manual-checklist.md` section 8 | tested (local); manual checklist (deployed, human step at first M1.5 deploy) |
| SM-9 | Page contacts only the gateway; store holds nothing beyond a non-UI client | `tests/integration/test_ui_static.py`, `tests/unit/test_ui_assets.py` (`test_no_absolute_external_url`), `tests/integration/test_ui_live.py` (`test_sm9_ui_session_leaves_the_same_rows_and_no_p1_text`); network panel in `docs/ui-manual-checklist.md` section 8 | tested (headers, scan, store); manual checklist (network panel) |
| SM-10 | Stop frees the slot or queue place within 2 s, 20 of 20 trials | `tests/integration/test_ui_live.py` (`test_sm10_stop_while_running_frees_the_slot`, `test_sm10_stop_while_queued_frees_the_queue_place`) | tested |

## Known gaps between requirements and code

- FR-33: a client `session_id` is validated and handed to the scheduler but not stored (no column). Recorded as PRD erratum E-1 (accepted, validated, not stored in M1); `docs/api.md` agrees.
- FR-11: the PRD bound is 60 seconds; the implementation refuses a revoked key within 30 seconds (lookup cache of 30 s).
- NFR-2 and SM-1/SM-2 are only partly exercised locally, as listed above.

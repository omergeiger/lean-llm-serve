# Operator guide

For the person who runs the service: configuration, running it locally, keys and tiers, limits, retention, engine wake and sleep, budget, alerts and certificate renewal. First deploy, updates and teardown live in [`deploy/RUNBOOK.md`](../deploy/RUNBOOK.md); this guide does not repeat them.

## How it fits together

An always-on gateway (this repository's image) serves the API, keys, queue, spend meter and TLS certificate. A GPU engine host (RunPod Secure Cloud pod running llama.cpp) is created when work arrives and terminated after `IDLE_MINUTES` idle, or after `HOST_MAX_UPTIME_H` awake. All state is one SQLite file under `DATA_DIR`.

## Run it locally (no GPU, no cloud)

Python 3.12 in the project virtual environment (nothing is installed outside `.venv`), from `projects/lean-llm-serve/`. The commands use `uv`; without it, run `python3.12 -m venv .venv` and use `.venv/bin/pip install -r requirements-dev.txt` and `.venv/bin/pip install -e . --no-deps` instead:

```
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
uv pip install --python .venv/bin/python -e . --no-deps
LLS_TEST_MODE=1 ENGINE_HOST=mock DEPLOYMENT_ID=dev TLS_MODE=off DATA_DIR=/tmp/lls-dev \
  .venv/bin/python -m lean_llm_serve
DATA_DIR=/tmp/lls-dev DEPLOYMENT_ID=dev .venv/bin/lls keys create alice --tier P1   # key printed once
```

The server listens on `127.0.0.1:8000`. `ENGINE_HOST=mock` needs `LLS_TEST_MODE=1`. To call it, use the key printed by `lls keys create`. For a quick check with no keys, add `AUTH_MODE=test` and send `Authorization: Bearer p0:admin` (P0) or `p1:guest` (P1); this works only in test mode on a loopback address.

Other checks:

- `tests/smoke.sh` starts a real server on a free loopback port with the mock engine, sends a few requests, and stops it.
- Tests: `.venv/bin/python -m pytest` (mock engine, no network). The default run skips tests marked `slow`.
- Load tests: `.venv/bin/python -m pytest -m load` runs the priority-under-load, overhead and sustained-load tests against the mock engine in-process. The sustained test is marked `slow` and lasts 20 s by default; set `LLS_LOAD_SECONDS` to change it, for example `LLS_LOAD_SECONDS=600 .venv/bin/python -m pytest -m load tests/load/test_sustained_load.py`.
- Local container with a self-signed certificate on `https://localhost:8443`: `cd deploy && docker compose up -d --build`, then `docker compose exec gateway lls keys create me --tier P0` and call `https://localhost:8443` with `curl -k` (the certificate is self-signed); stop with `docker compose down -v`. `deploy/compose.yaml` is for the mock engine only; never use it for a real deploy.

## Configuration

The service reads only `os.environ`; it never parses a `.env` file (your shell, compose or the container runtime supplies the variables). `.env.example` lists every variable. An empty value means the default. A bad value stops startup with a message naming the variable (never its value). Secrets are never put in the environment: use the `*_FILE` variables, pointing at files with mode 600.

Startup also refuses these combinations: `ENGINE_HOST=mock`, `ALERT_SENDER=mock` or `AUTH_MODE=test` without `LLS_TEST_MODE=1`; `TLS_MODE=off` outside test mode on a non-loopback `LISTEN_HOST`; input plus output token limits above `MODEL_CONTEXT_TOKENS`; `P1_MAX_SLOTS` not below `ENGINE_SLOTS`; budget percentages not in the order warn < cutoff < cap.

### Service

| Variable | Default | Meaning |
|---|---|---|
| `DEPLOYMENT_ID` | required | Short name, `[a-z0-9-]{1,32}`; used in engine pod names and email subjects. |
| `LISTEN_HOST` | `127.0.0.1` | Bind address. |
| `LISTEN_PORT` | `8000` | Bind port. |
| `MAX_BODY_BYTES` | `1048576` | Largest request body in bytes. |
| `REQUEST_TIMEOUT_S` | `120` | Longest total time per request, seconds; also the drain time at shutdown or cap. |
| `LOG_LEVEL` | `info` | `debug`, `info`, `warning` or `error`. |
| `UI_ENABLED` | `1` | Serve the web chat page under `/chat`. `0` removes the routes (they return the normal `404 not_found`); the API is unaffected. See "Web chat page" below. |

### Auth

| Variable | Default | Meaning |
|---|---|---|
| `AUTH_MODE` | `keys` | `keys` (real keys) or `test` (test-only keys, needs `LLS_TEST_MODE=1` and a loopback listener). |
| `MAX_INVITED_KEYS` | `10` | Most active P1 keys at once, 1 to 100. |

### Limits

Token figures are tokens; rates are per key.

| Variable | Default | Meaning |
|---|---|---|
| `P0_MAX_INPUT_TOKENS` | `6144` | Input limit, admin. |
| `P0_MAX_OUTPUT_TOKENS` | `2048` | Output cap and `max_tokens` default, admin. |
| `P1_MAX_INPUT_TOKENS` | `6144` | Input limit, invited. |
| `P1_MAX_OUTPUT_TOKENS` | `1024` | Output cap and `max_tokens` default, invited. |
| `P1_REQUESTS_PER_MIN` | `10` | Invited default, requests per minute. |
| `P1_TOKENS_PER_DAY` | `100000` | Invited default, tokens per UTC day. |
| `P1_WAKES_PER_KEY_PER_DAY` | `2` | Engine wakes one invited key may trigger per UTC day. |
| `P1_AWAKE_ALLOWANCE_MIN_PER_DAY` | `120` | Minutes of engine awake time per UTC day that invited traffic alone may account for. |

### Scheduler

| Variable | Default | Meaning |
|---|---|---|
| `ENGINE_SLOTS` | `4` | Concurrent generations, 2 to 64. |
| `P1_MAX_SLOTS` | `3` | Most slots invited requests may hold; must be below `ENGINE_SLOTS`. |
| `P0_MAX_DEPTH` | `20` | Admin queue depth. |
| `P0_MAX_WAIT_S` | `300` | Admin maximum queue wait, seconds (also covers an engine cold start). |
| `P1_MAX_DEPTH` | `10` | Invited queue depth. |
| `P1_MAX_WAIT_S` | `120` | Invited maximum queue wait, seconds. |
| `AVG_GEN_S_DEFAULT` | `15` | Starting estimate of generation time, seconds, for retry hints. |
| `WARMUP_RETRY_AFTER_S_DEFAULT` | `180` | Starting estimate of a wake, seconds, for `model_warming` hints. |

### Engine and model

| Variable | Default | Meaning |
|---|---|---|
| `MODEL_NAME` | `qwen3-30b-a3b-instruct-2507` | Name clients see and must use. |
| `MODEL_HF_REPO` | empty | Hugging Face repository of the weights (passed to the engine pod). |
| `MODEL_FILE` | empty | Weights file name. |
| `MODEL_SHA256` | empty | Expected hash; the pod verifies it before serving. |
| `MODEL_CONTEXT_TOKENS` | `8192` | Context per request slot, shown by `/v1/models`. |
| `MODEL_CACHE_DIR` | `~/.cache/lean-llm-serve/models/` | Weights cache; never inside the repository. |
| `ENGINE_IMAGE` | empty | Engine image by digest (`repo@sha256:...`); a tag is refused. |
| `ENGINE_URL` | empty | llama-server URL; required for `ENGINE_HOST=static`. |
| `ENGINE_API_KEY_FILE` | empty | File holding the llama-server key; `static` only. |
| `MOCK_TOKENS_PER_S` | `0` | Mock engine speed (0 = instant). |
| `MOCK_FIRST_TOKEN_DELAY_S` | `0` | Mock engine delay before the first token, seconds. |

### Engine host

| Variable | Default | Meaning |
|---|---|---|
| `ENGINE_HOST` | `runpod` | `runpod` (wake a pod on demand), `static` (always-on llama-server at `ENGINE_URL`), `mock` (tests). |
| `ENGINE_GPU_TYPES` | `A5000,3090,A40,L4` | GPU types tried in order when a pod is created. |
| `ENGINE_MAX_USD_H` | `0.59` | Highest accepted pod price per hour; a pod above it is terminated. Also the rate charged when a pod's rate is unknown. |
| `IDLE_MINUTES` | `15` | Idle minutes before the engine host is released. |
| `HOST_MAX_UPTIME_H` | `8` | Hours awake before release, even if busy (running requests finish first). |
| `WAKE_TIMEOUT_S` | `480` | Longest a wake may take, seconds. Raise it for the very first wake (model download). |
| `WAKE_MAX_ATTEMPTS` | `3` | Attempts to create a pod per wake, 1 to 10. |
| `RUNPOD_API_KEY_FILE` | empty | File holding the RunPod API key. |
| `RUNPOD_NETWORK_VOLUME_ID` | empty | RunPod network volume that holds the weights. |

### Cost

| Variable | Default | Meaning |
|---|---|---|
| `BUDGET_MONTHLY_USD` | `20` | Monthly budget in USD that the in-service meter checks. |
| `COST_FIXED_MONTHLY_USD` | `1.75` | Fixed monthly cost (the network volume), added to the estimate. |
| `BUDGET_WARN_PCT` | `70` | Warn stage, percent of budget. |
| `BUDGET_P1_CUTOFF_PCT` | `85` | Invited users refused from here. |
| `BUDGET_CAP_PCT` | `100` | All new generation refused from here. |

### Alerts

| Variable | Default | Meaning |
|---|---|---|
| `ALERT_EMAIL_TO` | empty | Recipient (comma-separated plain addresses). Empty turns alerts off. |
| `ALERT_EMAIL_FROM` | empty | Sender address; exactly one. |
| `ALERT_SENDER` | `smtp` | `smtp` or `mock` (test mode only). |
| `SMTP_HOST` | empty | SMTP server. |
| `SMTP_PORT` | `587` | SMTP port. |
| `SMTP_SECURITY` | `starttls` | `starttls` or `ssl`. |
| `SMTP_USER` | empty | SMTP user name. |
| `SMTP_PASSWORD_FILE` | empty | File (mode 600) holding the SMTP app password. |
| `SMTP_TIMEOUT_S` | `20` | SMTP timeout, seconds. |
| `ALERT_RETRY_DELAYS_S` | `60,300,1800` | Seconds between delivery attempts (4 attempts in all). |

### TLS

| Variable | Default | Meaning |
|---|---|---|
| `TLS_MODE` | `ip-acme` | `ip-acme` or `hostname-acme` (certificate files written by the renewal job), `selfsigned` (dev only), `off` (tests or loopback only). |
| `TLS_HOSTNAME` | empty | `selfsigned`: extra name or IP for the certificate. In production it is the VM's public IP, used by the certificate request. |
| `TLS_CERT_FILE` | empty | Certificate chain file; required for the two ACME modes. |
| `TLS_KEY_FILE` | empty | Private key file, mode 600 (group or other readable is refused); required for the two ACME modes. |

### Data

| Variable | Default | Meaning |
|---|---|---|
| `DATA_DIR` | `/var/lib/lean-llm-serve` | Database, admin socket and self-signed certificate. |
| `RETENTION_TIER_FILE` | empty | Optional TOML file with per-tier retention (below). |
| `LLS_TEST_MODE` | unset | `1` only in tests; unlocks the mock engine, mock alert sender and test auth. Never set it on a real host. |

Production also uses two compose-only variables, `LLS_PUBLISH_ADDR` and `LLS_SECRETS_DIR`, documented in `deploy/targets/oci-a1-gateway/.env.example`.

## Keys and tiers

All commands run against the same database as the service. On the gateway: `docker compose exec gateway lls ...` from `deploy/targets/oci-a1-gateway`.

| Task | Command |
|---|---|
| Create | `lls keys create <name> --tier P0\|P1 [--req-per-min N] [--tokens-per-day N]` |
| List (never shows secrets) | `lls keys list` |
| Change quota overrides | `lls keys set <name> [--req-per-min N] [--tokens-per-day N]` |
| Revoke | `lls keys revoke <name>` |
| Export names, tiers and hashes as JSON | `lls keys export` (to save it from the gateway container: `docker compose exec -T gateway lls keys export > keys-export.txt`) |

- `<name>` is 1 to 32 characters of `A-Z a-z 0-9 _ -`.
- The secret (`lls_...`) is printed once on stdout; only a hash is stored and it cannot be shown again. Copy it into a password manager.
- A revoked key is refused within 30 seconds (the gateway caches key lookups for 30 s; the PRD allows 60). Quota changes apply within the same 30 seconds.
- Creating a P1 key beyond `MAX_INVITED_KEYS` active keys is refused with a message; revoke one or raise the variable (at most 100).
- Use one P0 key per application, so one leak is one revoke.
- Onboarding a user: create the key, optionally set quotas, send them the key and [`docs/onboarding.md`](onboarding.md).
- Every key action is written to the audit table (without secrets).

## Limits and quotas

Defaults are in the Configuration tables. P0 has no per-key rate or daily-token quota unless you set an override; P1 has the defaults above. A per-key override beats the tier default, and `0` means none allowed. Requests per minute is a sliding window held in memory (a restart resets it). Daily tokens are persisted per key and UTC day: admission reserves `prompt + max_tokens`, and the reservation is settled to the tokens actually used when the request ends.

## Retention

Defaults: P0 prompt and completion content is kept 30 days; P1 content is never stored by the service (not in the database, logs or errors; the GPU provider processes prompts while the engine runs under its own terms, threat-model T26, and invited users are told this in the onboarding guide); request metadata (time, key id, tier, status, error code, token counts, queue wait, duration) is kept 30 days for every tier. The sweeper deletes expired data at startup and then hourly. Usage, wake and audit rows are kept 400 days.

To change periods, set `RETENTION_TIER_FILE` to a TOML file:

```toml
[tiers.P0]
content_days = 30
metadata_days = 30

[tiers.P1]
content_days = 0
metadata_days = 30
```

`content_days` is 0 to 90, `metadata_days` is 1 to 90. P1 `content_days` must be 0 or startup fails. Setting P0 `content_days = 0` turns content storage off for admin keys too.

Reading and purging stored P0 content (both are audited, without the content):

```
lls content get <id>                          # request id (decimal) or chatcmpl-... id
lls content get --since 2026-01-01 --until 2026-01-08   # JSON lines; range at most 31 days; until is exclusive
lls content purge <id>
lls content purge --before 2026-01-01
```

## Engine wake and sleep

- **On demand.** The first admitted request while the engine is asleep wakes it. P0 requests wait for it (up to `P0_MAX_WAIT_S`); P1 requests get `model_warming` immediately and the wake runs anyway. Token counting never wakes the engine.
- **Release.** After `IDLE_MINUTES` without a qualifying request, or `HOST_MAX_UPTIME_H` awake, the gateway drains running requests (up to `REQUEST_TIMEOUT_S`) and terminates the pod. The gateway stays up.
- **By hand**, over a Unix socket (`DATA_DIR/admin.sock`, mode 0600, owner only, never a TCP port), reached by running the CLI on the host over SSH:

  ```
  lls engine status     # state, uptime, idle time, budget snapshot
  lls engine wake       # refused at the budget cap
  lls engine sleep
  ```

  Each socket command is audited. Do not publish or forward the socket. These commands need the service running.
- **Invited wake limits.** Each P1 key may trigger `P1_WAKES_PER_KEY_PER_DAY` (2) wakes per UTC day; joining an awake engine does not count, failed and cancelled wakes do. Invited traffic as a whole may account for `P1_AWAKE_ALLOWANCE_MIN_PER_DAY` (120) minutes of awake time per day; after that P1 gets `rate_limit_exceeded` (message names `p1_awake`) until 00:00 UTC and P1 requests stop extending the idle timer. A key out of wakes sees `p1_wakes`. P0 keys and CLI wakes are exempt from both.
- **Residual risk (S23).** The wake limit is per key, so many invited keys can each still trigger their own wakes (each wake costs start-up time on the meter) before the shared allowance is used up. The P1 allowance and the monthly budget are the backstops, not a guarantee of few wakes. Response: revoke the offending key (`lls keys revoke`), or lower `P1_AWAKE_ALLOWANCE_MIN_PER_DAY` (or `P1_WAKES_PER_KEY_PER_DAY`) and restart the service.

## Usage

- `lls usage [--day YYYY-MM-DD] [--json]`: per-key requests, tokens, GPU seconds and wakes for a UTC day, plus awake time split into P0 and P1-only against the P1 allowance.
- `GET /admin/usage?day=YYYY-MM-DD` with a P0 key returns the same figures as JSON plus the budget snapshot and alert status (see the API reference).
- `gpu_s` per key is an allocation, not a measurement: the time a key's requests held a slot plus the start-up time of the wakes it triggered. Awake time is shared, so per-key figures do not sum to a bill.

## Budget

Two layers. Layer 1 is outside the service: you top up RunPod prepaid credit to exactly $20 on the 1st (UTC) with auto-pay off, so RunPod itself stops pods at $0. Layer 2 is the in-service meter: `estimate = COST_FIXED_MONTHLY_USD + sum over the month's wakes of awake hours x pod rate`. A pod with an unknown or zero rate is charged at `ENGINE_MAX_USD_H`. The estimate is compared with the month's budget (UTC month):

| Stage | Default | Effect |
|---|---|---|
| warn | 70% | `budget_warn: true` in `/readyz`; one email. Service unchanged. |
| P1 cutoff | 85% | Invited requests get `budget_cap_reached`; admin continues. One email. |
| cap | 100% | All new generation (P0 and P1) gets `budget_cap_reached` until the next month; running requests drain within `REQUEST_TIMEOUT_S`; the pod is terminated; wakes are refused. The gateway stays up. The cap state survives a restart. One email. |

Commands:

```
lls budget show [--json]       # estimate, budget, stage and cap state for this UTC month
lls budget set <usd>           # this month only, audited; next month starts from BUDGET_MONTHLY_USD
```

To raise the cap: top up RunPod first, then `lls budget set <usd>`. A stage never repeats inside a month, so raising the budget lifts refusals but sends no second email for a stage already reached. Monthly routine: on the 1st top up RunPod to $20; if the service data volume was ever lost, set the meter from the RunPod balance with `lls budget set` (the runbook, everyday operation, gives the figure; keys are lost too and must be reissued, as there is no import).

## Alerts

Budget emails go out once per stage per month, from `ALERT_EMAIL_TO` through the SMTP settings. Delivery runs off the request path, is retried (`ALERT_RETRY_DELAYS_S`), and a failure never changes request handling or the cap. Pending emails resume after a restart.

Interpretations to know (S25):

- At most one email per stage per month. A new month re-arms every stage.
- If one evaluation jumps over several stages, one email is sent for the highest stage; the lower ones are recorded as covered and send no email of their own.
- If you raise the cap after a 100% email and the spend later reaches 100% of the new budget in the same month, no second 100% email is sent. Use `lls budget show` and `/readyz`.

Commands: `lls alerts status [--json]` (alert state `off`, `misconfigured` or `ok`, the recipient masked, recent records with `sent`, `pending`, `gave_up` or `covered`) and `lls alerts test` (sends a test email through the running service). Run both after first deploy: a wrong SMTP setting is otherwise found only when a stage fires.

## TLS certificate renewal

Production uses a Let's Encrypt certificate for the gateway's IP address. Cron on the VM runs `deploy/targets/oci-a1-gateway/renew.sh` every 12 hours and at reboot; it runs a one-shot certbot container that does nothing unless the certificate is due, then copies the files to the TLS volume (`deploy-hook.sh`). Output goes to the system log with the tag `lls-renew`. The gateway checks the certificate files every 60 seconds and reloads them when they change, with no restart; a bad or mismatched new pair is rejected and the old certificate keeps serving. There is no systemd timer.

Expiry check from your Mac:

```
echo | openssl s_client -connect <gateway-ip>:443 2>/dev/null | openssl x509 -noout -enddate
```

The date should be a few days ahead and keep moving. If it is within 24 hours of expiry, run `./renew.sh` by hand from `deploy/targets/oci-a1-gateway` and read the `lls-renew` log. An expired certificate fails closed: clients refuse to connect. The exact cron lines are in the runbook, first-deploy step 4.

## Stopping and restarting

On SIGTERM the service fails every queued request at once with `503 queue_wait_timeout` (`Retry-After: 30`), refuses new queued requests the same way, lets running requests finish, then exits; it logs `shutdown_queue_failed count=N`. Clients that honor the retry hint recover when the service is back. A hard crash or host loss gives clients a connection error instead, which they should also retry. Queued requests are not persisted across a restart.

## Structured-output limits

For requests with `response_format` of type `json_schema`: the schema may nest at most 64 levels, and the model's output at most 16. Deeper output is returned as `502 structured_output_failed` (tokens are still charged), so a burst of those with a recursive schema points at the schema or the model, not at the service.

## Web chat page

The gateway serves a browser chat page at `https://<gateway-ip>/chat` (full https address; there is no http redirect). It runs in the same process and on the same port and certificate as the API: no extra host, process, port, store or secret.

- **What it serves.** A fixed list of 11 files (one HTML page, one CSS file, eight small JavaScript modules, one icon), read from the installed package once at startup and held in memory. Nothing is read from disk per request, so a path cannot reach any other file. Startup fails with a message naming the file if one is missing. The whole set is under 100 KB.
- **No key for the page, a key for everything else.** The files load without a key (a browser cannot send one when opening a page) and hold no data or secret. Everything the page then does goes through the normal API with the user's own key, so quotas, wake limits, budget stages, queue priority and retention apply to chat exactly as to any client of that key. The key is kept in page memory only.
- **Configured retention is shown to admins.** At startup the server writes the configured P0 `content_days` (see Retention) into the page. An admin chatting there is told that their messages and completed answers are stored for that number of days. If you change `RETENTION_TIER_FILE`, restart so the page shows the new number.
- **Headers (CSP).** Page responses carry a Content-Security-Policy that allows only the page's own origin for scripts, styles, images and network connections, forbids inline script and framing, and sets `nosniff`, no referrer and same-origin isolation headers. Only the `/chat` responses get these; API responses are unchanged. The page sets no cookies.
- **Disable it.** Set `UI_ENABLED=0` and restart. The `/chat` routes then return `404 not_found`; the API is unaffected.
- **Tell users the exact address.** A look-alike page on another address could collect keys, so tell invited users the exact `https://<gateway-ip>/chat` URL and suggest they bookmark it. The page shows the address it was loaded from beside the key field.
- **First deploy check.** A human browser checklist runs once at first deploy: [ui-manual-checklist.md](ui-manual-checklist.md), listed in the runbook.

## Deploy, update, teardown

See [`deploy/RUNBOOK.md`](../deploy/RUNBOOK.md): account setup, first deploy, first-wake checks, everyday operation, updates and teardown. Those are human-run steps that create or bill cloud resources.

## What invited users are told

The onboarding guide promises invited (P1) users that their prompts and answers are "not stored by the service": P1 `content_days` is fixed at 0 and startup refuses any other value. It also discloses that prompts are processed by a third-party GPU provider (RunPod Secure Cloud) and that the service cannot promise anything about that provider's own handling. The web chat page shows the same statements to the user, chosen by the key's tier. Keep both statements true: do not change either without updating [onboarding.md](onboarding.md), and check the provider's current privacy policy before go-live (see the runbook).

## Roadmap

Milestone 1 (this service) is LLM serving, and Milestone 1.5 adds the web chat page with no history or memory. Memory, tool calls, MCP and multi-agent support are planned for later and are not available.

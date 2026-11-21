# Deploy rehearsal (O7)

Status: doc walk-through done (cycle 43, infra-engineer). Local rehearsal done (qa-reviewer).

## Doc walk-through

Scope: every step of `deploy/RUNBOOK.md` read against `src/lean_llm_serve/`, `deploy/Dockerfile`, `deploy/hashes.sh`, `deploy/compose.yaml`, `deploy/targets/*`, `.env.example` (root and target) and `docs/operator-guide.md`. Nothing was run against a cloud account (D1). Local checks: `docker compose config` on the local compose and on the production compose (throwaway copy in /tmp with dummy values, then deleted), `tests/smoke.sh` (passes), the operator-guide local run (server, `lls keys create`, `lls engine status`, `/readyz`: all as documented), CLI sub-commands against `cli.py`, defaults in the operator-guide tables against `config.py` (all match).

### Steps and what was checked

| Runbook step | Checked against | Result |
|---|---|---|
| 0 Cost notes | ADR-0004 figures, `COST_FIXED_MONTHLY_USD`, `ENGINE_MAX_USD_H` | consistent |
| 1 Prerequisites | commands used later (docker, buildx, ssh-keygen, openssl, curl) | ok |
| 2 Oracle account and VM | no repo file involved | provider-only, see list below |
| 3 Prepare VM | package names, compose features used (profiles, `run --service-ports`, `read_only`, `name:`) | ok; buildx note below |
| 4 RunPod | `runpod.py` (`API_BASE` v2, `GET /pods`, Bearer header, pod-scope comment) | curl matches the adapter |
| 5 Engine image | `runpod-engine/Dockerfile`, build context | FIXED: path base was "repo root", must be the project directory; `<you>` lowercase |
| 6 Model hash | `entrypoint.sh` (URL pattern, name and repo regexes, hash format, marker) | FIXED: added public repo, single file at repo root, allowed characters, lowercase hex |
| 7 Secrets and env | `compose.yaml` mounts, `read_secret_file` (mode check `& 0o077`), target `.env.example` | FIXED: `chown ... /etc/lls/secrets/*` fails because the user shell cannot expand a glob in a 0700 directory owned by 10001 (now inside `sudo sh -c`); FIXED: private-repo clone had no credential step; FIXED: variables not in the target example (`WAKE_TIMEOUT_S`, `UI_ENABLED`, `P1_MAX_SLOTS`) were not explained; added the harmless `unknown variable LLS_*` startup warnings |
| 8 First deploy 1-7 | `docker compose config`, `renew.sh`, `deploy-hook.sh`, `cli.py`, `/healthz`, `/readyz` | order and commands ok; FIXED: `keys export` redirect now `exec -T` |
| 8 First-wake checks | `entrypoint.sh`, `runpod.py`, `config.py` | FIXED: `WAKE_TIMEOUT_S` was raised after the wake in the text, now before; FIXED: llama-bench model path is `/workspace/models/<file>` (script uses `/workspace/models`), not `/workspace/<file>`; FIXED: cross-reference "step 8, check 6" pointed at the wrong list; `/readyz` grep pattern matches the real JSON |
| 9 Everyday operation | CLI sub-commands, admin socket path | ok; FIXED: state-loss recovery named no command (now `lls budget set` with a figure, and says keys must be reissued) |
| 10 Updates | compose build context (`../../..`), `.dockerignore`, digest locations (Dockerfile, hashes.sh, certbot, engine Dockerfile) | ok; `hashes.sh` working directory stated |
| 11 Teardown | volume names (`lls-data`, `lls-tls`, `lls-certbot`) | ok |
| 12 Provider brief items | cross-references to steps | ok |
| 13 Cost checklist | env names against `config.py` | FIXED: `SMTP_PASSWORD_FILE` is fixed in compose, not set in `.env`; stage percentages are defaults, not in the example file |

### What was fixed (docs only)

- `deploy/RUNBOOK.md`: step 5 path base and lowercase owner; step 6 model repo and file constraints, hash format; step 7 secrets `chown`/`chmod` command, private-repo deploy-key note, extra `.env` lines and the two harmless warnings; first deploy `keys export -T`; first-wake check 1 order of `WAKE_TIMEOUT_S`; llama-bench path; two cross-references; cost checklist `SMTP_PASSWORD_FILE` and stage wording; state-loss recovery in everyday operation; `hashes.sh` working directory.
- `docs/operator-guide.md`: `uv` fallback, `curl -k` for the local self-signed container, `keys export -T`, state-loss wording.
- `.env.example`: `WAKE_TIMEOUT_S` comment.

### Problems needing deploy-file or source changes (Open Questions)

Not edited here, per the task. Each as a ready-to-use line:

1. OQ-A (low). The production `env_file: .env` also passes the compose-only `LLS_PUBLISH_ADDR` and `LLS_SECRETS_DIR` into the container; `config.py` warns "unknown variable ... ignored" for both at every start. Options: (a) leave it, the runbook now says it is harmless; (b) replace `env_file` with an explicit `environment:` list in `targets/oci-a1-gateway/compose.yaml` (long, drifts from `config.py`); (c) add the two names to `KNOWN_LLS_VARS` in `src/lean_llm_serve/config.py` (backend change, one line plus test). Recommend (c) at the next config change, (a) until then.
2. OQ-B (low). `targets/oci-a1-gateway/.env.example` omits `WAKE_TIMEOUT_S`, `UI_ENABLED` and `P1_MAX_SLOTS`, which the runbook asks you to set. Options: (a) add them as empty lines (`WAKE_TIMEOUT_S=`, `UI_ENABLED=`, `P1_MAX_SLOTS=`; empty means default, so no behavior change); (b) leave and rely on the new runbook sentence. Recommend (a).
3. OQ-C (low). `renew.sh` calls `docker compose ... run` without `-T`; under cron there is no TTY. Compose v2 normally detects this, but it cannot be proven offline. Options: (a) add `-T` to `renew.sh` (harmless interactively); (b) leave and check the first cron run in the log; (c) wrap with `script`. Recommend (a).
4. OQ-D (cosmetic). `targets/runpod-engine/Dockerfile` header shows `docker buildx build ... -f deploy/targets/runpod-engine/Dockerfile ...`, which does not match the runbook (context is the engine folder, no `-f`; with `-f` from the project root the `COPY entrypoint.sh` would fail). Options: (a) change the comment to the runbook command; (b) leave. Recommend (a).
5. OQ-E (medium, product). There is no way to restore keys after state loss: threat-model T30 says "keys need not be reissued", but `lls keys` has no import and the export holds hashes only. Options: (a) accept reissue for M1 (the runbook now says so; amend T30 wording); (b) add `lls keys import <export file>` (backend change, audited, hashes only); (c) back up the data volume (rejected by T13: it holds P0 content). Recommend (a) for M1, (b) only if you expect to rebuild the VM often.

### Steps only a real deploy can check

- Oracle: sign-up, A1 capacity in the home region, security list and host iptables, idle-reclaim, boot volume "Oracle-managed" encryption label.
- Ubuntu 24.04 `docker.io` plus `docker-compose-v2`: whether `docker compose build gateway` warns about a missing buildx plugin (if so, `sudo apt-get install -y docker-buildx`), the build time and memory on 1 OCPU / 2 GB, and that the aarch64 wheels in `requirements-hashed.txt` install.
- Let's Encrypt IP-address certificate: `shortlived` profile acceptance, HTTP-01 through the OCI NAT to the private IP, certbot 5.10.0 flags, the second `./renew.sh` being a no-op, deploy-hook ownership, the 60-second reload.
- Cron and `logger`/`journalctl -t lls-renew` on the VM (OQ-C).
- RunPod: Restricted key scope (the 403 and 200 checks), $20 credit and auto-pay settings, Secure Cloud stock and data-center pinning (AD-29), pod id charset, rate field (`costPerHr` vs v2 names), GHCR public pull, `/app/llama-bench` presence, VRAM fit with 4 slots, proxy-URL surface (`/props`, `/metrics`, `/slots` refusal), stream usage chunk.
- Hugging Face: that the chosen repo and file satisfy the new constraints in step 6 and that the hash on the page matches.
- SMTP: the chosen mailbox accepts STARTTLS on 587 from the Oracle VM (`lls alerts test`).
- Browser checks in `docs/ui-manual-checklist.md`, speed and cold-start numbers (NFR-3, NFR-4).

## Local rehearsal (Docker)

Status: done (cycle 43, qa-reviewer), 2026-11-21. Docker daemon up. Loopback only (127.0.0.1:8443), self-signed TLS, mock engine, `deploy/compose.yaml` used unmodified. Production target files were not run (they need real secrets, a certificate authority and a cloud engine; D1). No file under `deploy/` was edited.

Rehearsal-only setting: the mock engine is slowed to 5 tokens/s so a stream lasts long enough to stop. It is passed in a separate override file outside `deploy/`: `tests/rehearsal/compose.slow-mock.override.yaml` (`MOCK_TOKENS_PER_S: "5"`, `MOCK_FIRST_TOKEN_DELAY_S: "0.2"`). The plain `deploy/compose.yaml` runs the same way without it (streams finish instantly).

Commands are run from the project directory (`projects/lean-llm-serve/`). `B=https://127.0.0.1:8443`; `-k` is needed only because the certificate is self-signed per start.

| # | Step | Command | Result |
|---|---|---|---|
| 1 | Build and start | `docker compose -f deploy/compose.yaml -f tests/rehearsal/compose.slow-mock.override.yaml up -d --build` | Network, volume `lls-local_lls-data`, container `lls-local-gateway-1` started; log: `Uvicorn running on https://0.0.0.0:8000`, `WARNING TLS_MODE=selfsigned: dev/fallback only ...` |
| 2 | Image size | `docker image ls lean-llm-serve:local` | 212MB (cab1db8808a5) |
| 3 | Health | `curl -ksS $B/healthz` ; `curl -ksS $B/readyz` | `{"status":"ok"}` ; `{"status":"ok","engine":"ready","budget_warn":false}` |
| 4 | Create key | `docker compose ... exec -T gateway lls keys create rehearsal --tier P0` | `created key rehearsal (id a5722dcfb092, tier P0)`, key shown once (47 chars; throwaway, kept only in a mode-600 file in /tmp, deleted after) |
| 5 | /chat served | `curl -ksS -D - -o /tmp/chat.html $B/chat` | `HTTP/1.1 200 OK`, `content-type: text/html; charset=utf-8`, 2288 bytes; assets `/chat/app.mjs` 200 text/javascript, `/chat/app.css` 200 text/css, `/chat/icon.svg` 200 image/svg+xml |
| 6 | UI security headers | same response | `content-security-policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'`; `x-content-type-options: nosniff`; `x-frame-options: DENY`; `referrer-policy: no-referrer`; `permissions-policy: camera=(), microphone=(), geolocation=(), payment=()`; `cross-origin-opener-policy: same-origin`; `cross-origin-resource-policy: same-origin`; `cache-control: no-cache` |
| 7 | No key refused | `curl -ksS -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{"messages":[{"role":"user","content":"x"}]}' $B/v1/chat/completions` | `401` |
| 8 | Streamed chat | `curl -ksSN -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' -d '{"messages":[{"role":"user","content":"hello there"}],"max_tokens":12,"stream":true}' $B/v1/chat/completions` | 14 `chat.completion.chunk` events, last line `data: [DONE]` |
| 9 | Non-stream chat | same without `"stream":true`, `max_tokens` 8 | `"object":"chat.completion"`, content `alpha bravo charlie delta echo foxtrot golf`, usage present |
| 10 | Stop (client disconnect mid-stream) | `curl -ksSN --max-time 1.5 ... -d '{"messages":[{"role":"user","content":"long story"}],"max_tokens":200,"stream":true}' $B/v1/chat/completions` | curl `(28) Operation timed out after 1501 milliseconds with 1742 bytes received`, 8 data events seen; server did not log an error; `lls usage` went from `2 reqs / 22 tokens / 4.0 GPU_S` to `3 reqs / 31 tokens / 5.5 GPU_S` (only the 9 tokens generated before the stop were counted, not 200); next request on the same key returned `200` in 1.47 s (slot freed, no stuck stream) |
| 11 | Engine status | `docker compose ... exec -T gateway lls engine status` | `"state": "ready"`, budget `estimate_usd` 1.75 of 20.0 (8.8 %), `capped: false` |
| 12 | Container hardening | `docker inspect lls-local-gateway-1 ...`; `exec -T gateway sh -c 'id; touch /app/x'` | `user=10001:10001 ro=true caps_drop=[ALL] sec=[no-new-privileges:true] pids=256 mem=536870912`; `uid=10001(lls)`; `touch: cannot touch '/app/x': Read-only file system`; `docker stats`: 62.84MiB / 512MiB |
| 13 | Host smoke | `tests/smoke.sh` | `smoke OK on http://127.0.0.1:61183` (exit 0) |
| 14 | Teardown | `docker compose ... down -v` ; `docker ps` | container, network, volume Removed; `docker ps` empty; no `lean_llm_serve` host process; `docker ps -a`, `docker network ls`, `docker volume ls` filtered on `lls` all empty |

Observations (not failures):

- `/healthz` has no `Strict-Transport-Security` header. The UI and API are served directly over TLS by the service; HSTS is not in the PRD or the threat model, so this is a note only. Over a self-signed certificate HSTS would be harmful anyway.
- The local image `lean-llm-serve:local` (212MB) is left in the Docker image cache (an image, not a container or process; remove with `docker image rm lean-llm-serve:local` if wanted).
- The partial-token accounting on Stop (step 10) confirms usage is billed for generated tokens only.

Only a real deploy can check (in addition to the list above): the production target compose (`deploy/targets/oci-a1-gateway/compose.yaml`) running with a real certificate, real secrets mounts and the RunPod engine; HTTPS in a real browser including the page actually rendering under the CSP (`docs/ui-manual-checklist.md`); Stop through a real engine (llama-server connection close) rather than the mock.

# lean-llm-serve runbook (human-run)

Deploy, update and tear down the service. Written for a person at a keyboard; nothing here has been run against a real account, and no agent ever runs it. Follow the steps in order the first time.

Design in one paragraph: an always-on gateway (this repo's image) on an Oracle Always Free Ampere A1 VM serves the API, keys, queue, spend meter and the TLS certificate. A RunPod Secure Cloud RTX A5000 pod runs llama.cpp with Qwen3-30B-A3B-Instruct-2507 Q4_K_M. The gateway creates the pod when work arrives and terminates it after 15 idle minutes (or 8 hours awake). Weights live on a RunPod network volume. Details: `docs/design.md`; decisions: `docs/adr/`.

Files used:

| Path | Purpose |
|---|---|
| `deploy/Dockerfile`, `deploy/hashes.sh` | gateway image (python base pinned by digest, hashed requirements) |
| `deploy/compose.yaml` | local mock-engine run only (test mode). Never use it for a real deploy |
| `deploy/targets/oci-a1-gateway/` | production gateway: `compose.yaml`, `.env.example`, `renew.sh`, `deploy-hook.sh` |
| `deploy/targets/runpod-engine/` | engine image: `Dockerfile`, `entrypoint.sh` (hash check, flags) |

## 0. Cost notes

| Item | Idle month | Typical month (45 GPU-awake hours) |
|---|---|---|
| Oracle A1 gateway (Always Free) | $0 | $0 |
| RunPod network volume, 25 GB at $0.07/GB-month | $1.75 | $1.75 |
| RunPod A5000 Secure Cloud, $0.27/h (checked 2026-11-20) | $0 | about $12 |
| **Total** | **about $1.75** | **about $14** |

Hard cap: you top up RunPod prepaid credit to exactly $20 on the 1st, auto-pay off. When it reaches $0 RunPod stops pods; the gateway meter (`BUDGET_MONTHLY_USD=20`) is the second layer and emails at 70, 85 and 100 percent. Nothing else in this runbook costs money. If a step asks for a paid item (domain, static IP, load balancer, paid support), stop and ask. The checklist in section 13 collects every cost control in one place.

## 1. What you need on your Mac

- Docker (running), `git`, an SSH key pair (`ssh-keygen -t ed25519`), `openssl`, `curl`.
- A GitHub account for the engine image (public GHCR package), or a Docker Hub account. The image holds no secrets and no weights.
- A mailbox for budget alerts, ideally a dedicated one, with an app password and SMTP submission (port 587, STARTTLS).

## 2. Oracle Always Free account and the gateway VM

1. Sign up at oracle.com/cloud/free. A credit card is needed for identity verification; Oracle says it is not charged unless you upgrade. A temporary hold may appear and clears in a few days. Pick the home region carefully: it is permanent, and free A1 capacity differs by region. If VM creation says "Out of host capacity", retry later or choose a less busy region before you create anything else.
2. Keep the account Free Tier only. In Billing, create a budget of $1 with an alert to your email (a safety net; Always Free resources should never bill).
3. Networking: create a VCN with the wizard ("VCN with internet connectivity"). In the public subnet's security list, allow ingress TCP 443 and TCP 80 from 0.0.0.0/0, and TCP 22 from your own IP only (change it if your IP changes). Egress stays default (allows SMTP 587 and the RunPod API).
4. Compute: create an instance, image Ubuntu 24.04 (aarch64), shape VM.Standard.A1.Flex with **1 OCPU and 2 GB** (inside the 2 OCPU / 12 GB Always Free allowance), the public subnet, "assign a public IPv4 address", your SSH public key. Keep the default 50 GB boot volume. Note the **public IP** and the **private IP** (instance details).
5. Do not reserve a public IP or add other paid items. The ephemeral public IP stays across stop and start. If it ever changes, the next renewal issues for the new IP and clients update their base URL.
6. Idle reclaim: Oracle may reclaim Always Free VMs that look idle for 7 days. After the first week, open the instance metrics (CPU, network, memory). If reclaim is a risk, upgrade to Pay As You Go (Always Free resources stay unbilled) with the $1 budget alert, or move the gateway (one deploy-target folder).

## 3. Prepare the VM

SSH in (`ssh ubuntu@<public-ip>`), then:

```
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git
sudo usermod -aG docker ubuntu     # log out and in again
```

Host firewall: the Oracle Ubuntu image ships restrictive iptables rules. Docker's published ports are forwarded and normally work, but if `curl` to 443 or 80 from outside fails with the security list open, add `sudo iptables -I INPUT -p tcp --dport 443 -j ACCEPT` and the same for 80, then persist with `sudo netfilter-persistent save`. Keep 22, 80 and 443 as the only inbound ports. Nothing else listens on the host.

### Host disk encryption

OCI encrypts boot and block volumes at rest by default with Oracle-managed keys. In the console, open the boot volume and confirm "Encryption: Oracle-managed". This is the control for the SQLite store and the key hashes at rest (threat-model R31); it protects against a lost disk, not against Oracle or a compromised VM. Do not add LUKS: it blocks unattended reboots, and a customer-managed key (Vault) is a paid item. The gateway volume has no automatic snapshots or backups (T13): never enable backup policies on it.

## 4. RunPod account and the model volume

1. Create the account. **Billing: add exactly $20 credit, turn auto-pay (auto-reload) off, turn the low-balance email on.** This credit is the hard monthly cap.
2. Create a **Restricted** API key with Pods scope only (`pods:read`, `pods:write`). Save it to your password manager. Check the scope: calling a billing or user endpoint from the API reference with this key must return 403, and `GET https://api.runpod.io/v2/pods` must return 200:
   ```
   curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $KEY" https://api.runpod.io/v2/pods
   ```
   Set the variable without leaving the key in shell history: `read -rs KEY` (paste, Enter), then `unset KEY` afterwards. (Use the key from a shell variable, never on a shared screen. This is the only direct call you make with it; it reads your own empty pod list.)
3. Create a **25 GB network volume** in a **Secure Cloud** data center that currently shows A5000 stock. Note the volume ID. The volume pins every pod to that data center; if A5000 is sold out there, the gateway falls back to 3090, A40, L4 in the same data center.
4. Do not create pods by hand. The gateway creates and terminates them.

### RunPod data and logging policy check (before go-live)

Read RunPod's privacy policy, its data and logging documentation and its Trust Center (trust.runpod.io). Confirm that the SOC 2 Type II scope covers Secure Cloud, and note what the policy says about prompt and request logging at the proxy and on the GPU host. Record the result, with the date and the pages read, in `docs/threat-model.md` under T26 (GQ-12). The proxy and the host can see prompts in plaintext while processing; invited users are told this ("processed by a third-party GPU provider, not stored by the service"). If the policy is not acceptable, stop here and raise it.

## 5. Build and publish the engine image

The pod needs a start script (model hash check, flags), so the engine is a thin wrapper over the pinned upstream llama.cpp CUDA image. From the project directory on your Mac (`projects/lean-llm-serve/` inside your clone; all paths below are relative to it):

```
docker login ghcr.io                       # a token with write:packages; kept in your Docker keychain, not in the repo
docker buildx build --platform linux/amd64 \
  -t ghcr.io/<you>/lls-engine:<yyyymmdd> --push deploy/targets/runpod-engine
docker buildx imagetools inspect ghcr.io/<you>/lls-engine:<yyyymmdd>     # copy the Digest line
```

`<you>` must be lowercase. In GitHub, set the package visibility to **public** (RunPod pulls it without credentials; it contains no secrets or weights). The value for `ENGINE_IMAGE` is `ghcr.io/<you>/lls-engine@sha256:<digest>`: always by digest, never by tag.

## 6. Model hash and weights

1. Choose the GGUF: Qwen3-30B-A3B-Instruct-2507, Q4_K_M, about 18.6 GB, Apache 2.0, from a Hugging Face repo you trust. Note the repo (`owner/name`) and the exact file name. The start script downloads `https://huggingface.co/<repo>/resolve/main/<file>` with no token, so the repo must be public (not gated), the file must be a single GGUF at the repo root (not in a subfolder, not split into shards), and the name may use only letters, digits, `.`, `_` and `-`.
2. On that file's Hugging Face page, copy the SHA256 shown for the file. Compare it against a second source if the publisher gives one (for example the model card). This is the `MODEL_SHA256` value (64 lowercase hex characters; the gateway and the pod both refuse anything else).
3. The first wake downloads the file once into the volume (about 18.6 GB; D7 approval for this download was given at Gate 2, GQ-1). The pod checks the hash before starting the server and refuses to start on mismatch. A `.verified` marker on the volume skips the re-hash on later wakes. If you change the file or the hash, the pod verifies again.
4. Weights are never in this repo and never on your Mac.

## 7. Secrets and environment on the VM

Secrets are files outside the git clone, owned by the container user (uid 10001), mode 0400:

```
sudo install -d -m 0700 -o 10001 -g 10001 /etc/lls/secrets
sudo sh -c 'umask 077; cat > /etc/lls/secrets/runpod_api_key'        # paste the key, Enter, Ctrl-D
sudo sh -c 'umask 077; cat > /etc/lls/secrets/smtp_password'         # paste the app password, Enter, Ctrl-D
sudo sh -c 'chown 10001:10001 /etc/lls/secrets/*; chmod 0400 /etc/lls/secrets/*'     # inside sh: your own shell cannot list the 0700 directory, so it cannot expand the *
```

(Pasting leaves no value in shell history. If the key file ends with a newline, that is fine.)

Then the environment file:

The VM needs read access to the repo. If it is private, create a read-only deploy key on the VM (`ssh-keygen -t ed25519 -f ~/.ssh/lls_deploy -N ''`, add `~/.ssh/lls_deploy.pub` in GitHub under the repo's Settings, Deploy keys, write access off, and clone with `GIT_SSH_COMMAND='ssh -i ~/.ssh/lls_deploy -o IdentitiesOnly=yes'`), or use a public repo. The clone holds no secrets.

```
git clone <your repo url> ~/lean-llm-serve && cd ~/lean-llm-serve/projects/lean-llm-serve/deploy/targets/oci-a1-gateway
cp .env.example .env && chmod 600 .env && nano .env
```

Fill in: `LLS_PUBLISH_ADDR` (VM private IP), `TLS_HOSTNAME` (VM public IPv4), `DEPLOYMENT_ID` (`[a-z0-9-]`, up to 32), `ENGINE_IMAGE` (the digest reference from step 5), `RUNPOD_NETWORK_VOLUME_ID`, `MODEL_HF_REPO`, `MODEL_FILE`, `MODEL_SHA256`, and the alert variables:

| Variable | Meaning |
|---|---|
| `ALERT_EMAIL_TO` | where budget emails go; empty turns alerts off (do not leave it empty) |
| `ALERT_EMAIL_FROM` | sender address (the mailbox) |
| `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_SECURITY` (`starttls`), `SMTP_USER` | the mailbox's submission server |
| `smtp_password` file | the app password, from `/etc/lls/secrets` (never an env value) |

`.env` is git-ignored. Variables that are not in the example (`WAKE_TIMEOUT_S`, `UI_ENABLED`, `P1_MAX_SLOTS` and the rest of `.env.example` at the project root) go in as extra `NAME=value` lines; unset ones keep their defaults. Startup logs two warnings, `unknown variable LLS_PUBLISH_ADDR ignored` and the same for `LLS_SECRETS_DIR`: these two are compose-only and the warning is harmless. `LISTEN_HOST` is fixed to `0.0.0.0` inside the container in `compose.yaml` on purpose, and the only reachable path is the publish line, which binds one specific address (`LLS_PUBLISH_ADDR`:443). Never edit the publish to `0.0.0.0` or drop the address. `LLS_TEST_MODE` must never be set here (it unlocks the mock engine; threat-model R29).

## 8. First deploy

All commands on the VM, in `deploy/targets/oci-a1-gateway`.

1. **Build the image** (on the VM, so it is native aarch64; takes a few minutes):
   ```
   docker compose build gateway
   docker image ls lean-llm-serve:prod
   ```
2. **Issue the TLS certificate** (Let's Encrypt IP-address certificate, T1). Ports 80 and 443 must be open in the security list and host firewall, and nothing else may listen on 80:
   ```
   ./renew.sh
   ```
   It runs a one-shot certbot container that listens on port 80 for a few seconds, then the deploy hook copies the key and chain into the `lls-tls` volume (key mode 600, owner 10001). Short-lived certificates last about 6 days; renewal runs every 12 hours (below). If issuance fails because the IP-address or `shortlived` profile is not accepted, do not fall back to `TLS_MODE=selfsigned` as a steady state: it is a dev fallback with a 30-day certificate and no renewal (threat-model R26). Raise it instead; a domain (`hostname-acme`) is the alternative.
   Then run `./renew.sh` a second time at once: it must report the certificate as not due and must not request a new one (the deploy hook must not run). If it issues again on every run, stop and raise it: the 12-hour cron would hit Let's Encrypt duplicate-certificate limits and open port 80 twice a day for nothing (threat-model R34).
3. **Start the gateway:**
   ```
   docker compose up -d gateway
   docker compose logs --tail 50 gateway
   ```
   Startup stops on a bad configuration or an unreadable cert or key, and says which variable.
4. **Schedule renewal** (cron, no systemd unit). `crontab -e`, add (adjust the path):
   ```
   17 */12 * * * cd $HOME/lean-llm-serve/projects/lean-llm-serve/deploy/targets/oci-a1-gateway && ./renew.sh 2>&1 | logger -t lls-renew
   @reboot sleep 90 && cd $HOME/lean-llm-serve/projects/lean-llm-serve/deploy/targets/oci-a1-gateway && ./renew.sh 2>&1 | logger -t lls-renew
   ```
   The gateway reloads the files by itself within 60 seconds; no restart.
5. **Create the admin key** and an invited key (`lls keys` talks to the database; the key prints once):
   ```
   docker compose exec gateway lls keys create admin-main --tier P0
   docker compose exec gateway lls keys create friend-1 --tier P1
   ```
   Use one admin key per reference app so one leak is one revoke. Store the keys in your password manager. Export key hashes off-box after changes: `docker compose exec -T gateway lls keys export > keys-export.txt` (`-T` keeps terminal line endings out of the file), then move the file off the VM.
6. **Alert path:** `docker compose exec gateway lls alerts status` then `docker compose exec gateway lls alerts test`. Confirm the email arrives. A wrong SMTP setting is otherwise found only when the first stage fires.
7. **From your Mac:** `curl https://<public-ip>/healthz` (a certificate for an IP is trusted by normal clients, no flags needed) and `curl -H "Authorization: Bearer <admin key>" https://<public-ip>/v1/models`.

### First-deploy checks (first wake)

Do these once, with the admin key, watching the RunPod console. The adapter was verified against the provider docs, not a live account (threat-model R18).

1. Wake by hand: `docker compose exec gateway lls engine wake`, then poll `docker compose exec gateway lls engine status`. The first wake downloads and hashes the model; expect 10 to 25 minutes. The default `WAKE_TIMEOUT_S` is 480 s and ends the first wake with a timeout and a pod termination if the download is slower. So before the first wake, add `WAKE_TIMEOUT_S=1800` to `.env` and run `docker compose up -d gateway` to apply it (do this while the engine is asleep: recreating the container reaps a warm pod); remove the line and apply again afterwards. The model is on the volume, so later wakes only load it (1.5 to 4 minutes).
2. **AD-29, data center pinning.** In the RunPod console, open the running pod and confirm it is **Secure Cloud**, in the **same data center as the network volume**, with the volume mounted at `/workspace`, on an A5000 (or a listed fallback). If it landed elsewhere or without the volume, terminate it (`lls engine sleep`), record it, and stop: the gateway does not pass a data center id and relies on the volume to pin it.
3. **Pod id.** The pod id must be lowercase letters and digits only. A `pod_` style id is refused by the gateway (fail closed): the wake fails with a clear error; record it.
4. **Rate.** `lls engine status` (or `lls usage`) must show a numeric hourly rate at or under `ENGINE_MAX_USD_H` (0.59). A missing or non-numeric rate aborts the wake and terminates the pod (fail closed).
5. **Engine surface.** While awake, open the pod's proxy URL (`https://<pod-id>-8080.proxy.runpod.net`) from your Mac: `/health` and `/v1/models` answer; `POST /v1/chat/completions`, `/slots`, `/props` and `/metrics` must not answer without a key (401 or 404). The per-wake key is known only to the gateway.
6. **Streaming usage.** Send a streamed request through the gateway; the final chunk should carry token usage. If not, the gateway counts tokens itself (tested); note it.
7. **Fit and speed.** Check VRAM in the console (the plan expects about 21.5 to 22 of 24 GB with 4 slots). If the pod fails with an out-of-memory error, set `ENGINE_SLOTS=3` and `P1_MAX_SLOTS=2` (it must stay below `ENGINE_SLOTS`) and change `--parallel 3 --ctx-size 24576` in `deploy/targets/runpod-engine/entrypoint.sh`, rebuild and republish the engine image (step 5), update `ENGINE_IMAGE`. Measure tokens per second and cold-start time from a few requests and write them down. Check whether RunPod offers a pod-side lifetime limit; if so, set it to 8 hours (`HOST_MAX_UPTIME_H`).
8. **Speed measurements (NFR-3, NFR-4; PRD A-10 says these are estimates until measured here).** Write the numbers in your notes; if one misses its target, raise a PRD change request, do not tune around it.
   - **llama-bench (raw tokens per second).** In the RunPod console open the pod's web terminal and run, with the model path from the start script (`/workspace/models/`, the file named in `MODEL_FILE`):
     ```
     /app/llama-bench -m /workspace/models/<MODEL_FILE> -ngl 99 -fa 1 -ctk q8_0 -ctv q8_0 -p 1600 -n 256 -r 3
     ```
     Record `pp1600` (prompt) and `tg256` (generation) tokens per second. NFR-3 needs at least 30 generated tokens per second for one request. The running server already holds most of the 24 GB, so the bench may fail with out of memory; if it does, or if `/app/llama-bench` is not in the image, do not install anything: use the end-to-end number below instead and note that llama-bench was skipped.
   - **End-to-end generation speed (always do this one).** With the pod warm and no other traffic, send one request with `"max_tokens": 256` through the gateway and divide `usage.completion_tokens` by the wall-clock seconds (`curl -w '%{time_total}'`). Do three runs and keep the median. Repeat with `"stream": true` and note the time to the first chunk (`%{time_starttransfer}`); the NFR-4 target is 2 s or less at p95 for P0, and 10 s or less for a 256-token JSON answer.
   - **Cold-start timing (create to ready).** Starting from asleep (`lls engine status` shows asleep), run `date +%s; docker compose exec gateway lls engine wake` and, in a second terminal, poll `until curl -fsS https://<public-ip>/readyz | grep -Eq '"engine": ?"ready"'; do sleep 5; done; date +%s`. The difference is the cold start. Time the first wake (model download) and the first wake after that (model already on the volume) separately; only the second is the everyday number. Compare it with the 1.5 to 4 minute estimate in first-wake check 1 and with `WAKE_TIMEOUT_S`.
9. `docker compose exec gateway lls engine sleep`. In the RunPod console confirm no pod remains. The meter and the console balance should agree to within cents (`lls usage`).
10. Week one: check the Oracle instance metrics against the idle-reclaim thresholds.

### First-deploy UI checks (web chat page, human-run, not blocking)

After the first-wake checks above, once the engine is warm: run the browser checklist in [`docs/ui-manual-checklist.md`](../docs/ui-manual-checklist.md) against `https://<public-ip>/chat`. It confirms that browsers accept the IP-address certificate for a page (PRD A-11), the key and notice behavior, rendering, the supported browsers and 360 px layout, accessibility, that the page contacts only the gateway (SM-9), the page-load time (NFR-16) and the invited-user first answer within 3 minutes (SM-8). It needs no new resource or secret. It is a human step like the speed checks and does not block Release-ready. To switch the page off at any time, set `UI_ENABLED=0` in `.env` and run `docker compose up -d gateway`.

## 9. Everyday operation

- **Admin socket.** Power and budget commands go over a Unix socket inside the container (`DATA_DIR/admin.sock`, mode 0600, never a TCP port), reached by running the CLI inside the container over your SSH session:
  ```
  docker compose exec gateway lls engine status          # also: wake, sleep
  docker compose exec gateway lls budget show            # also: budget set <usd> (this month only, audited)
  docker compose exec gateway lls usage
  ```
  Do not publish or forward this socket.
- **Monthly top-up, on the 1st (UTC):** top RunPod credit up to **exactly $20**, auto-pay off. Keep the balance above $0: at $0 RunPod stops pods, storage keeps billing, and if the balance stays at $0 the volume may eventually be terminated (no documented day count), which means re-downloading the 18.6 GB model (needs D7 approval again).
- **Certificate expiry check** (from your Mac, weekly or after any reboot):
  ```
  echo | openssl s_client -connect <public-ip>:443 2>/dev/null | openssl x509 -noout -enddate
  ```
  The date should be at most a few days ahead and keep moving. If it is within 24 hours of expiry, run `./renew.sh` by hand and read `journalctl -t lls-renew`. An expired certificate fails closed: clients refuse to connect.
- **Budget emails:** at 70 percent (warning), 85 percent (invited P1 refused) and 100 percent (all generation refused, pod terminated, gateway stays up). `lls alerts status` shows delivery state.
- **After a rebuild or restart:** the gateway reaps its own warm pod at boot by design. If the data volume was lost (rebuilt VM, `down -v`), the meter restarts at the fixed cost with no spend and `cap_state` is clear. Set it from the RunPod balance: `docker compose exec gateway lls budget set <usd>` with `<usd>` = the current RunPod balance plus `COST_FIXED_MONTHLY_USD` (1.75), so the cap falls where the real credit runs out (threat-model T30). Keys are lost too: there is no import command, so create new keys and hand them out again (the `keys export` file holds names, tiers and hashes for reference only).

## 10. Updates

Update when the engine is asleep (`lls engine status`); recreating the container reaps a warm pod.

```
cd ~/lean-llm-serve && git pull
cd projects/lean-llm-serve/deploy/targets/oci-a1-gateway
docker compose build gateway && docker compose up -d gateway
docker compose logs --tail 30 gateway
curl https://<public-ip>/healthz
```

Dependency changes: regenerate `requirements-hashed.txt` with `deploy/hashes.sh` (needs Docker; run on your Mac, from `projects/lean-llm-serve/`), and review the diff. A changed hash for an unchanged pin is a red flag. Rebuild on a schedule (monthly): the base image gets no automatic security updates and no image scanning runs (R30).

### Bump an image digest

Digests are pinned in four places. For each, get the index digest, replace it, rebuild, and rerun the checks in step 8.

| Image | Where pinned | Get the new digest |
|---|---|---|
| python 3.12 slim (gateway) | `deploy/Dockerfile` (`PYTHON_IMAGE`) **and** `deploy/hashes.sh` (keep them identical) | `docker buildx imagetools inspect python:3.12-slim` |
| certbot | `deploy/targets/oci-a1-gateway/compose.yaml` | `docker buildx imagetools inspect certbot/certbot:latest` (note the version with `docker run --rm --entrypoint certbot <ref> --version`) |
| llama.cpp CUDA (engine base) | `deploy/targets/runpod-engine/Dockerfile` | `docker buildx imagetools inspect ghcr.io/ggml-org/llama.cpp:server-cuda` |
| engine image (what the pod runs) | `ENGINE_IMAGE` in the VM's `.env` | step 5: publish, inspect, copy the Digest line |

Use the index (list) `Digest:` line, not a per-platform digest, so the same line works on arm64 and amd64. After bumping the llama.cpp base, repeat first-deploy checks 1 to 8 (flag spellings can change between releases).

## 11. Teardown

1. `docker compose exec gateway lls engine sleep`; confirm in the RunPod console that no pod exists.
2. Export keys off-box if you will rebuild: `lls keys export`.
3. `docker compose down` stops the gateway and keeps data. `docker compose down -v` also deletes the key store, the TLS files and the certbot state; there is no backup.
4. RunPod: delete the network volume (stops the $1.75/month), delete the Restricted API key, leave the balance to expire or ask for a refund per RunPod's terms.
5. Oracle: terminate the instance (and its boot volume), delete the VCN, delete the budget. Delete the GHCR package if no longer needed.
6. Shred local copies of keys and `.env` from the VM before terminating it.

## 12. Open items from the provider brief (human-briefs/providers.md)

| Item | Status |
|---|---|
| RunPod volume at a $0 balance | Resolved in the brief (may eventually be terminated, no day count). Control: step 9 monthly top-up, low-balance email on |
| Oracle Free Tier billing wording | Resolved (card not charged unless upgraded). Control: step 2, Free Tier only, $1 budget alert |
| RunPod SOC 2 scope | Check the Trust Center in step 4 and record the result in threat-model.md T26 |
| Unverified: account closure reports | Accepted; keep `keys export` off-box; the gateway moves by one deploy-target folder |
| Unverified: pod id charset, data-center pinning, `cost` meaning | First-deploy checks 2 to 4 (step 8) |
| Unverified: `stream_options.include_usage` on llama-server | First-deploy check 6 |

## 13. Cost-guardrail checklist

Tick each item at first deploy and re-check it every month (routine below). Sources: `docs/adr/0004-cost-control.md` (GQ-4, GQ-9, GQ-11) and `docs/design.md` sections 7.1, 7.2 and 12.

**Provider side (layer 1, the real cap)**

- [ ] **RunPod prepaid credit, auto-pay OFF.** Billing page: auto-pay disabled, no saved card set to charge automatically.
- [ ] **Balance is exactly $20 after the top-up on the 1st (UTC).** The balance carries over, so top up the difference, not another $20. Never load more than the cap: the balance is the hard stop. The $1.75/month volume bills from the same balance.
- [ ] **Low-balance email ON** (RunPod billing settings), sent to a mailbox you read.
- [ ] **Secure Cloud only.** Volume in a Secure Cloud data center; the gateway never requests Community Cloud. If a pod in the console says Community, terminate it and stop.
- [ ] **Oracle account Free Tier only.** Do not upgrade to paid except as the step 2 idle-reclaim remedy (Pay As You Go with the $1 budget alert; Always Free resources stay unbilled). A temporary card verification hold is normal and is released by the bank. Keep the $1 budget alert from step 2.
- [ ] **No extra paid items without approval:** domain, load balancer, reserved or static IP (use the free ephemeral address), extra block or object storage, paid support, and egress beyond the free allowance. If a step seems to need one, stop and ask.

**In-service meter (layer 2, set in the gateway `.env` from step 7, never in git)**

- [ ] `BUDGET_MONTHLY_USD=20`, with stages (the stage values are the defaults and are not in the example file; add them only to change them) `BUDGET_WARN_PCT=70`, `BUDGET_P1_CUTOFF_PCT=85`, `BUDGET_CAP_PCT=100`. At 70% warn, at 85% invited (P1) users are refused, at 100% all generation is refused and the pod is terminated while the gateway stays up.
- [ ] `ALERT_EMAIL_TO` is set (empty means alerts are off), with `ALERT_EMAIL_FROM`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY` and `SMTP_USER`. `SMTP_PASSWORD_FILE` is fixed in `compose.yaml` to `/run/secrets/smtp_password` (the 0400 file from step 7; no password in `.env`).
- [ ] `lls alerts test` delivered an email (step 8, item 6 of the first-deploy list, not first-wake check 6), and `lls alerts status` shows no `misconfigured`.
- [ ] `HOST_MAX_UPTIME_H=8` (the pod is terminated after 8 hours awake) and `IDLE_MINUTES=15` (terminated after 15 idle minutes). Raising either raises worst-case daily spend; change them only with a reason and re-read the cost notes.
- [ ] **Raising the cap mid-month:** top up RunPod first, then `docker compose exec gateway lls budget set <usd>`. Order matters: a meter above the real balance only makes RunPod the one that stops you. There is no wake override at the cap; raising the cap is the only path. After a raise, no stage email is sent for any stage up to the highest one already reached this month (R38, see `docs/threat-model.md`); enforcement is unaffected, so check `lls budget show` and `/readyz` `budget_warn` yourself for the rest of the month.

**Monthly verification routine (1st of the month, UTC, about 10 minutes)**

1. RunPod billing: note last month's spend, top the balance up to exactly $20, confirm auto-pay is still off and the low-balance email is still on.
2. RunPod console: no pod is running, and no pod or volume exists that you did not create (volume is 25 GB, Secure Cloud).
3. `docker compose exec gateway lls budget show`: the new UTC month, stage cleared, cap state clear, `budget_usd` back to 20 (a mid-month `budget set` applies to that month only).
4. `lls alerts status`: delivery healthy; run `lls alerts test` if unsure.
5. Compare the meter's estimate for last month with the RunPod spend. A gap of more than about 10% (a rule of thumb, not a spec) means the rate or wake accounting is off: investigate before the next top-up.
6. Oracle console: account still Free Tier, no paid resource, no charges.

**Worst-case overshoot (ADR-0004).** The most you can lose in a month is the credit you loaded: $0 over it, because RunPod stops all pods at a $0 balance. A gateway crash with the pod up burns at most the remaining credit (and the 8-hour limit applies if the gateway is alive). Oracle is $0 while the account stays Free Tier. The PRD tolerance is 10% ($22); this design uses none of it. The one exposure is the volume: left at a $0 balance it may eventually be terminated, so keep the monthly top-up.

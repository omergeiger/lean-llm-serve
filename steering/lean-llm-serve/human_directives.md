## Standing Directives

D1. Local only. Never use cloud credentials, and never run cloud CLIs or IaC in a way that creates, changes or bills resources. Deployment is a human step from `projects/lean-llm-serve/deploy/RUNBOOK.md`.
D2. Open-weight models only: models whose weights are publicly downloadable under a license that allows this use. Never proxy to closed-model APIs.
D3. Keep it lean: the fewest moving parts that meet the goal. Every new runtime dependency or service needs a one-line reason in an ADR. No Kubernetes, service mesh or managed ML platform unless I approve.
D4. Two approval gates. No design work starts until I approve a specific PRD version in `## Answers`. No build work starts until I answer every design decision and approve the design. Any change to the PRD's scope needs my approval again.
D5. I make the open decisions: hosting provider, inference engine, model(s), priority policy, auth, cost limits and language/stack. Propose them through the PRD or ADRs and Open Questions, and don't build past an undecided one.
D6. Never commit secrets, keys or tokens. Configure through environment variables and keep a committed `.env.example`.
D7. Local tests must run on this Mac without a GPU (mock engine or a tiny model). Downloading any model weights over 2 GB needs my approval. Model weights never go inside this repo: use the engine's default cache (for example `~/.ollama`, `~/.cache/huggingface`) or `~/.cache/lean-llm-serve/models/`, configured through an env var listed in `.env.example`.
D8. Reference use cases are read-only: `DebatingAgents`, `TextAuditAI` and `EnglishUnseenTutorAgent`. Read their docs (and code if a doc is unclear) only to learn the intended workloads for the PRD and the design. Never write, run, install, build or run git commands in them. Never open `.env*` files (other than `.env.example`), keys, `node_modules/`, `venv/` or `dist/`. Don't copy their code or private content verbatim into this repo. Summarize the use case instead.
D9. Milestones: M1 is LLM serving only. M2 is support for agentic applications: tool calling, server-side conversation history for all tiers (with KV-cache-friendly handling), and per-session cost, with TextAuditAI's agentic version as the first target. Applications own the agent loop, the tools and any multi-agent orchestration; the service runs no agent loops and implements no tools. Service-run tools (web search, MCP, local tools), agent loops, multi-agent and memory notes are tentative M3 (`docs/archive/m3-candidates.md`), re-evaluated after M2 ships. M1 and M2 choices must not block M3, but M3 features are not built until I approve a PRD revision that includes them. Leave extension points, not implementations.
D10. No system-wide changes on this Mac without my approval. Not allowed unless I approve it in `## Answers`: `brew install/upgrade/uninstall`, global package installs (`npm -g`, `pipx`, `uv tool install`, `pip` outside a project virtual environment), `curl | sh`-style installers, starting or registering background services or daemons, and editing shell profiles or global config (for example `git config --global`, anything under `~/.claude`). Allowed without approval: project-local environments inside `projects/lean-llm-serve/` (venv, node_modules), building and running Docker images and containers when Docker is already running, model downloads within D7, and running the project's own processes for tests and smoke checks (stopped before the cycle ends). System services are not allowed without approval (for example `brew services`, `launchctl`, a persistent `ollama serve`). If work needs a missing tool or a stopped service (for example the Docker daemon), raise it as an Open Question naming the exact command for me to run, and work on something else.

## Cycle Overrides

<!-- One-off instructions, numbered O1, O2, ...; supersede consensus Next Action. Remove when satisfied. -->

O6. Unattended run (from 2026-11-21 until I remove this). I may be away; keep the team moving:
  - Within the approved PRD and the accepted ADRs (for M1.5: PRD v5 once approved, and the M1.5 definition in Answers), decide yourselves: choose the option most consistent with the ADRs, design.md and the PRD, record it in consensus.md under `## Assumed Decisions - pending human review` (decision, reason, cycle, where it is implemented), and keep going. Number new entries from AD-81. I review that list when I return.
  - Gate 1 and Gate 2 still end the cycle with their block signals. Otherwise use `## Loop Signal: block` only as a last resort: for a true gate matter (a PRD scope change, or superseding an accepted ADR) or a D10 action not pre-approved, and only when no other planned work can proceed. Otherwise add the Open Question and continue with unaffected work.
  - Disputes: record them per AP4 as escalated Open Questions, take the owner's position provisionally for unaffected work, and continue.
  - If Docker is unavailable, continue with work that does not need it and note it.
  - Phase advances after Gate 2 (Build, Harden, Release-ready) follow the PROMPT rules and need no approval from me. Nothing is deployed to any cloud (D1). M1.5 is release-ready (cycle 42); O7 and O8 are complete. Now follow O9. Do not write `## Loop Signal: done`; M2 work is limited to the PRD in Define under O9, and nothing of M2 is designed or built without my approval.


O9. Revise the M2 PRD after Gate 1 feedback (Define only). Current Phase stays `Define`. Product-manager first: write PRD v7 from v6 per "PRD v6 answers (Gate 1)" in `## Answers` and the revised D9. Move the M3 material out of the PRD into `docs/archive/m3-candidates.md`: the removed v6 requirement text, the review-log rows that concern only it, OQ-20 to OQ-23, and section 3.6 parts that assume service-run loops or tools; mark the file "tentative M3, not requirements; re-evaluated after M2 ships". In `prd.md`, keep only a short M3 paragraph in section 11 pointing to that file. Reviews before Gate 1: the architect and the security-engineer, one round each on the changed sections only (AP2). Then the product-manager answers each comment once, marks v7 `Awaiting approval`, raises Gate 1 with short product Open Questions (options plus recommendation) and ends with `## Loop Signal: block - awaiting PRD approval`. No design, no code, and no change to M1 or M1.5 code, deploy files or the runbook in Define. Do not write `## Loop Signal: done`.

## Answers

<!-- Responses to Open Questions from consensus.md. Gate approvals must name the exact version, e.g. "PRD v2 approved". -->

### PRD v1 answers (Gate 1, round 1)

**Gate 1 decision: PRD v1 is not approved.** Product-manager: fold the answers below into PRD v2 and close OQ-1 to OQ-10 in the document. This round is product-manager only: no architect or security-engineer review of v2 before the gate (zero review rounds, within the AP2 cap). Submit v2 to Gate 1 in the same cycle. The architect and security-engineer review after I approve, at the start of Design.

- **OQ-1 Outside users:** A. Up to 10 known people, with keys issued by hand. Design so this can grow to 50, or 100 at most, through configuration only. Public signup is out of scope.
- **OQ-2 Priority tiers:** Two tiers by key. P0 = admin (the owner, me; all my reference apps use admin keys). P1 = invited users (the known people from OQ-1). A third tier for anyone with an open link may come later: leave room for it, but it is out of scope for M1.
- **OQ-3 Starvation protection:** B. Requests may age or be promoted within P1, but nothing is ever promoted to P0 or ahead of admin requests.
- **OQ-4 Invited-user limits:** A as defaults (10 requests/min and 100k tokens/day per invited key), with every limit configurable.
- **OQ-5 Capacity and budget:** Admin requests always go first. Invited users are served when there is spare capacity. Otherwise they are delayed (a late response within the queue-wait limit) or rejected with a retry-after hint; the team proposes the thresholds. I have not set a dollar figure yet. The architect proposes the monthly cap, the warn threshold and the behavior at the cap, with cost estimates per hosting option, in the hosting/cost ADR for my approval at Gate 2. Keep this consistent with OQ-2, OQ-3, OQ-4 and OQ-10.
- **OQ-6 API shape:** A. OpenAI-compatible chat-completions, as the simpler and more common approach.
- **OQ-7 Streaming:** A if the chosen engine gives it cheaply. Otherwise defer it to a later version.
- **OQ-8 Data retention:** Set per tier in configuration. Admin (P0): store prompt and completion content for 30 days, for debugging. Invited users (P1): never store content. Metadata is kept 30 days for every tier.
- **OQ-9 Models:** A. One general model.
- **OQ-10 Idle behavior:** B. Shut down after N idle minutes and accept cold starts. N is configurable and set to suit the chosen hosting platform. If the chosen platform makes always-on cheap, always-on is acceptable instead.

### PRD v2 guidance (Gate 1, round 2)

- **Idle shutdown vs lean footprint (FR-27 vs NFR-9):** the lean footprint takes precedence. Do not add an always-on wake component just to make idle shutdown work. If auto-wake needs one, the architect recommends the option without it and I accept a weaker idle behavior: for example, the operator wakes the service by hand or on a schedule, cold starts take longer, requests fail with the model-warming error while it wakes, or anything in flight or in memory at shutdown is lost. Raise it as a PRD change request on FR-27 per AP3 and keep the design lean.
- **Gate 1 decision: PRD v2 approved.** The guidance above on FR-27 applies during Design.

### Gate 2 early answers (before the ADR revision)

- **Behavior at the cap (ADR-0004):** A1. At 100% of the cap, refuse all generation, admin included, and stop the host.
- **Budget (ADR-0001, ADR-0004):** the proposed $150 cap and the $87 typical month are far above my target. Rework the serving stack for the lowest possible cost:
  - Target: free if it can still serve the reference use cases with a non-trivial open-weight model. Otherwise the monthly hard cap is **$10**, covering everything.
  - Money goes to the compute instance only. Pay for always-on only if that is the cheapest way to meet the use case. Any other paid item (domain, load balancer, static IP, storage, egress, paid add-ons) needs my explicit approval and should be avoided.
  - Any cloud provider is acceptable (AWS, Google Cloud, Cloudflare, Oracle, or others), including free tiers, CPU-only instances and spot/preemptible capacity. I already have some work on Cloudflare and Google Cloud.
  - If no option within $10 meets an approved PRD requirement (for example throughput, latency, cold start or model size), keep the cheapest option and raise a PRD change request per AP3 naming the requirement and the gap. Show what each option costs and what it gives up.
  - Verify every price figure against current provider pricing and state the date checked. Do not rely on remembered prices.
- **Hosting direction (ADR-0001):** I lean towards a VM on a cloud provider that I pay for (or a free-tier VM). Serverless or managed platforms are not preferred.
- **Domain / TLS (ADR-0003):** I own no domain name. Design TLS without one, with no extra long-running process (NFR-9) and no paid item unless I approve it. Once the host is chosen, the runbook tells me how to check which domains or hostnames I already have on Cloudflare or Google Cloud.
- **A feasible option to consider (not a requirement):** an ~8B open-weight model on a CPU-only, always-on free-tier VM, such as Oracle Cloud Always Free (ARM, 4 cores, 24 GB RAM) or an equivalent. I am fine with that tradeoff. Compare it honestly with the alternatives and recommend what fits best.
- **Portability (design requirement):** design so the service is easy to move to another provider or extend later. Keep provider- and platform-specific parts behind thin interfaces or configuration: the inference engine and model, the deploy target and packaging, host power/idle actions, cost-meter rates and TLS/hostname setup. The core service (API, queue, auth, quotas, usage, retention) must not depend on any one provider. Keep the abstractions lean: plain interfaces and config, not frameworks or extra processes.
- **CR-1:** left undecided on purpose. If the chosen host is always-on, CR-1 no longer applies; say so at Gate 2. Raise it again only if the recommended host shuts down when idle.

### Gate 2 answers, round 1 (on cycle 4's GQ-1 to GQ-7 and CR-2)

**Gate 2 decision: the design is not approved yet.** The architect revises ADR-0001, ADR-0004 and design.md according to the answers below. After this feedback, reviewers get at most 1 round, on the changed sections only (AP2). Then resubmit to Gate 2 with short questions.

- **GQ-1 (ADR-0001), not approved: 3-5 tok/s is not acceptable.** Rework the serving stack on a paid tier:
  - Budget: up to **$50/month**, targeting about **$20/month**. This supersedes the $10 cap in "Gate 2 early answers". The other budget rules still apply: money goes to compute; any other paid item needs my explicit approval and should be avoided; verify every price against current provider pricing and state the date checked.
  - Explore several providers, not one: Google Cloud is fine, and so are others (for example AWS, Hetzner, OVH, DigitalOcean, Vultr, Oracle paid shapes, GPU clouds). Consider stronger CPU VMs, smaller or faster models (including MoE models with few active parameters), and GPU options. Always-on is not required: stop-on-idle is acceptable if it is clearly the better value (CR-1 then applies again).
  - Show 3-4 options in the $15-50 range with real cost, expected tokens/second and the estimated time for each reference use case. Recommend the best fit around $20, and say what the $50 end buys on top.
  - The VM preference, the lean footprint and the portability requirement from "Gate 2 early answers" still apply.
- **CR-2 (NFR-3, NFR-4):** (c), raise the budget, as above. If the best option within $50 still misses NFR-3 or NFR-4, raise a new PRD change request naming the requirement, the measured or estimated gap, and the cost to close it.
- **GQ-4 (ADR-0004), not approved as worded.** I need an **external, pre-set spend cap**, enforced by the provider or the billing arrangement, not only by the service estimating its own spend:
  - Set the cap in advance: **$20/month** if the research shows $20 is enough, otherwise up to **$50/month** at most.
  - Rank the external mechanisms by how hard they stop spend, for example: fixed-price monthly plans whose price cannot be exceeded, prepaid credit, provider budget actions that stop the instance, and budget alerts (notify only). Say which ones need an extra component or credentials, and keep it lean.
  - The in-service meter may stay as a second layer. Behavior at the cap stays A1.
- **GQ-3 (ADR-0003):** approved. Hashed keys in SQLite (keys option A) and TLS **T1** (Let's Encrypt IP-address certificate), with T2 as the fallback. If the new host makes T1 unworkable (for example, no stable public IP without a paid item), say so at Gate 2.
- **GQ-2 (ADR-0002):** approved as proposed: in-process queue with a slot reserved for P0, per-key fairness for P1, 2 slots, P0 waits up to 300 s, P1 up to 120 s. The slot count may change with the new host; if so, state the new value at Gate 2.
- **GQ-5 (ADR-0005):** approved. Python 3.12 with starlette, uvicorn, httpx and jsonschema as the only runtime dependencies.
- **GQ-6 (ADR-0006):** confirmed. OpenAI-compatible chat completions, with streaming in M1.
- **GQ-7 (ADR-0007):** confirmed. Two tiers (P0 admin, P1 invited) and per-tier retention, as in PRD v2.
- **Hosting lean (GQ-1 follow-up):** I lean towards a **GPU VM that stops when idle**, which brings CR-1 back. Make it the lead option if the research supports it, and still show the best always-on CPU option for comparison.
- **Cap precision (GQ-4 follow-up):** the external cap may be approximate. Up to **10% over the cap I set** is acceptable (for example, $22 on a $20 cap), so billing-lag alerts or budget actions that stop the instance are acceptable if their lag stays within that margin. Show the worst-case overshoot for the recommended mechanism.
- **CR-1:** open again, because I lean towards a stop-on-idle GPU. In ADR-0001, compare these wake options for the recommended GPU host, with cost, extra parts, credentials needed and what users experience while it is stopped:
  - W1: manual wake (I start the VM from the console, the CLI or a script); requests fail while stopped.
  - W2: a provider-native schedule (for example, GCP instance schedules) that starts and stops the VM at set hours, plus idle shutdown and manual wake outside them.
  - W3: a small free wake-on-request front (for example, a Cloudflare Worker or a scale-to-zero function) that starts the VM and answers "warming, retry after N s".
  - W4: split hosting: the gateway (API, auth, queue, meter) runs always-on on a free CPU VM and starts or stops a separate GPU engine VM on demand, through the existing Engine interface, returning the model-warming error (FR-8) while it starts.
  **I prefer W4:** a free always-on CPU gateway with a GPU engine VM woken on demand. Make W4 the lead option and design it fully: the free gateway host (same provider as the GPU or a different one; any cross-provider traffic cost), the credential scoped to starting and stopping only the GPU VM, how long a cold start takes, idle shutdown of the GPU VM, and whether the gateway can serve a small CPU model as an optional fallback while the GPU is waking. Still compare it honestly with W1+W2, and flag anything that makes W4 a poor fit. My earlier guidance stands: the lean footprint comes first, and an extra component needs a clear reason (D3). Fold the chosen wake behavior into PRD v3 together with CR-2 if the PRD has to change.
- **Domain check (Cloudflare / Google Cloud):** deferred until deployment. Design for T1 with no domain.
- **Google Cloud credit (checked 2026-11-20):** no usable credit. The $300 free-trial welcome credit expired (Jul 2026). The only active credit, a "Trial credit for GenAI App Builder" (about ₪2,830, until Jun 2027), is limited to Google's managed GenAI App Builder products and does not cover Compute Engine VMs or GPUs; do not count it. My only billing account is **Closed**, so any Google Cloud option (including a free e2-micro gateway) needs me to reopen or create a billing account at deployment, as a runbook step. Compare Google Cloud on price alone, with no credit advantage.

### Gate 2 answers, round 2 (on cycle 7's questions)

- **Human briefs:** `projects/lean-llm-serve/docs/human-briefs/` holds ad hoc background briefs my assistant writes at my request, outside the framework (see its README). Architect: link `human-briefs/providers.md` (Oracle Cloud and RunPod) from design.md sections 6 and 13, maintain it from now on, update it if the provider choice changes, and resolve its "Open items" (RunPod volume at a $0 balance, the Oracle Free Tier billing wording, RunPod Secure Cloud SOC 2) in it and in the runbook.
- **GQ-1 (ADR-0001):** approved, option **A**. W4 split hosting: an Oracle Cloud Always Free A1 gateway (always on), and a RunPod **Secure Cloud** RTX A5000 24 GB pod woken on demand and terminated when idle, running Qwen3-30B-A3B-Instruct-2507 Q4_K_M on llama.cpp. GPU fallback order as in design.md 5.2. **D7 approval:** the 18.6 GB weight download to the RunPod network volume (never to this Mac or the repo). Secure Cloud only, never Community Cloud. The RunPod pod being a container and not a VM is accepted.
- **GQ-12 (security S14, threat T26):** option **A**, accepted with disclosure. RunPod's HTTPS proxy and the GPU host can see prompts in plaintext while processing. The invited-user promise is worded "not stored by the service", and invited-user onboarding states that prompts are processed by a third-party GPU provider. The runbook reads RunPod's data and logging policy before go-live and records the result in threat-model.md. End-to-end TLS to the pod (TCP port, TLS in llama-server, pinned certificate) stays a ready follow-up, not M1 work.
- **GQ-4 (ADR-0004):** approved. External cap: RunPod prepaid credit with auto-pay **off**, topped up by hand on the 1st of each month to a balance of exactly **$20** (low-balance email on). Oracle account kept Free Tier only. Second layer: the in-service meter (warn 70%, P1 cutoff 85%, cap 100%). Raising the cap mid-month: top up, then `lls budget set <usd>`.
- **GQ-9 (behavior at the cap):** option **A**, keep the gateway up. At 100%: refuse all new generation (P0 and P1) with `budget_cap_reached` and retry-after at the next month, let running requests finish within `REQUEST_TIMEOUT_S`, persist `cap_state`, and terminate the GPU pod. The free gateway stays up and keeps answering with the error. This refines A1 (everything billed stops); powering off the gateway is not required.
- **New requirement, budget email alerts (architect designs it, PM adds it to PRD v3):** send me an email when the in-service meter crosses each stage: warn 70%, P1 cutoff 85%, cap 100%. One email per stage per month (no repeats); include the stage, the month-to-date estimate, the cap, and what happens next (for example, how to raise the cap).
  - **Configuration:** the recipient address and every delivery setting come from environment variables listed in `.env.example` (for example `ALERT_EMAIL_TO`, plus the sender and SMTP settings). My real address and any credential never go in the repo; I set them at deployment. Alerts are off when the recipient is empty, and in local tests (use a mock sender).
  - **Lean delivery:** propose the leanest way to send, with no paid item, no new long-running process and preferably no new runtime dependency (for example Python's standard `smtplib` with an app password for an existing mailbox, or a provider's free email tier). Give the D3 one-line reason if you add a dependency, and note the new outbound connection and secret for the security engineer.
  - **Failure:** a failed email is logged and retried a few times, and never blocks or changes request handling or the cap.
- **GQ-11 (security S12, threat T27, wake abuse):** option **A**, approved. Invited users (P1) only: at most **2 wakes per key per day** (using an already-awake GPU does not count; failed or cancelled wakes do), and a global P1-only awake allowance of about **2 h per day**, after which P1 gets `rate_limit_exceeded` with retry-after the next day and P1 requests no longer extend the idle timer. **Admin (P0) is exempt** from both: no wake or awake limits, only the monthly cap and the `HOST_MAX_UPTIME_H` safety ceiling. Every wake is audit-logged with the key id, and GPU-seconds are counted per key. **Every figure is configuration** (env vars listed in `.env.example`): wakes per key per day, P1 awake allowance, `IDLE_MINUTES`, `HOST_MAX_UPTIME_H`, and the 70/85/100% stage thresholds. Changing them needs no code change.
- **GQ-8 (CR-1, wake behavior):** approved. W4 (the gateway wakes the GPU on demand) with `IDLE_MINUTES=15`, a 5 min cold-start limit (NFR-6), and `HOST_MAX_UPTIME_H=8`, all configurable. While waking: P0 waits in the queue (up to 300 s), and P1 gets `model_warming` with retry-after. CR-1 is closed by this answer.
- **GQ-2 (ADR-0002):** approved. 4 slots on the GPU, P1 at most 3 (one always free for P0); waits unchanged (P0 up to 300 s, P1 up to 120 s). Configurable.
- **GQ-3 (ADR-0003):** approved. T1 Let's Encrypt IP-address certificate on the Oracle gateway, and a random per-wake engine key protecting the GPU endpoint.
- **GQ-10 (fallback):** approved, **no** CPU fallback model on the gateway in M1; keep the seam for later.
- **GQ-5 to GQ-7:** unchanged, as approved in round 1.
- **PRD v4 pre-approval:** "PRD v4 approved", defined as PRD v3 plus exactly these four changes, and nothing else:
  1. **GQ-9:** at the cap, the gateway stays up and returns `budget_cap_reached` (option a; resolves v3's pending item in FR-22 and section 9 rule 3).
  2. **Budget email alerts:** a new functional requirement: email the admin at the 70%, 85% and 100% stages, once per stage per month, recipient and delivery settings from configuration, off when unset, failures never affect requests or the cap (see the email-alerts answer above).
  3. **GQ-11:** P1 wake limits (2 wakes per key per day, about 2 h P1-only awake time per day), admin exempt, all figures configurable (FR-21 and section 9).
  4. **GQ-12:** the invited-user promise is worded "not stored by the service" (US-10 and retention wording), and invited-user onboarding discloses that prompts are processed by a third-party GPU provider.
  If any of the four cannot be written as worded, do not approve v4: raise it as an Open Question. I will take a final look at v4 at the end of the cycle.
- **Gate 2 (design):** not yet approved. I will approve the design at the end of cycle 8 after reviewing the updated ADRs and design.md.

### Gate 2 final (on cycle 8's questions)

- **Gate 2 decision: Design approved.** ADR-0001 to ADR-0007 as accepted in cycle 8, and design.md as of cycle 8. Build may start.
- **PRD v4 confirmed** after my final look (v3 plus exactly the four pre-approved changes).
- **P1 awake allowance (FR-21 interpretation):** keep it as written. Once invited users have used the daily P1 allowance (about 2 h), they are refused with `rate_limit_exceeded` until the next day, even while admin traffic keeps the GPU awake. I may relax this after deployment.

### Unattended-run pre-approvals (D10, 2026-11-21)

Allowed without asking, all project-local inside `projects/lean-llm-serve/`:
- A project virtual environment on Python 3.12 (`~/.pyenv/shims/python3.12`, version 3.12.13, or `uv venv --python 3.12`), and installing the project's pinned dependencies into it with its own pip or `uv`.
- Pulling public Docker images pinned by digest (for example the Python base image, the llama.cpp server image, certbot), and building and running the project's own images and containers while Docker is running. Stop every container and process the project started before the cycle ends.
- Downloading a tiny open-weight model under 2 GB (D7) to `~/.cache/lean-llm-serve/models/` or the engine's default cache for a local integration test, configured through an env var in `.env.example`.
Still not allowed without me: brew, global installs, system services or daemons, shell profile or global config changes, any cloud account action (D1), and model downloads over 2 GB.

### Assumed-decision review (2026-11-21, partial)

- **AD-9 (FR-7 token caps):** confirmed for now: output P0 2048 / P1 1024, input 6144 (fits the 8,192-token slot), all configurable. Revisit after deployment by measuring real DebatingAgents transcript sizes; tune by configuration (fewer, larger slots) or app-side trimming.
- **AD-21 (pause after a failed wake):** confirmed: the pause (up to 300 s) applies to P0 too; operator `lls engine wake` stays exempt. P0 is not exempt.
- AD-1 to AD-8, AD-10 to AD-20 and AD-22 to AD-24 are not yet reviewed; keep them as assumed.
- **AD-31 (admin socket):** confirmed. `lls engine wake/sleep/status` and `lls budget set` reach the service only through the local Unix socket `DATA_DIR/admin.sock` (0600, peer-uid check per AD-40, audited, never TCP); the operator runs them over SSH on the gateway VM.

### After M1 release-ready (2026-11-21)

- **FR-33 (session_id):** keep PRD erratum E-1 for M1 (session_id accepted and validated, not stored). Add session_id storage to the M2 PRD revision, where it serves per-session cost roll-up (ADR-0004 M2 impact).
- **Assumed decisions AD-1 to AD-65:** accepted for now as recorded in consensus.md. I may review them later; any change will come as a new answer.

### M1.5 definition (2026-11-21)

- **M1.5 is approved scope:** a lean, ChatGPT-like web chat UI that talks to the lean-llm-serve gateway through its existing OpenAI-compatible chat-completions API (streaming included). It comes after M1 and before M2. D9's M1 and M2 rules otherwise stand: M2 agentic features (memory, tool calls, MCP, multi-agent, session_id storage) stay out of scope, and M1.5 must not block M2.
- **No memory in M1.5 (decided):** nothing is stored on the server for the UI, and nothing is kept across page reloads. The current conversation lives only in the open page, which sends the prior turns with each request. Conversation history and memory are deferred to M2, with the M2 memory feature and session_id storage. The PM may raise browser-only history as an option at Gate 1, but must not assume it.
- **Users and access:** the same two tiers and keys as M1 (P0 admin, P1 invited). No signup, no new tier, no change to quotas, wake limits, the budget cap or the per-tier retention, unless raised as an Open Question.
- **PRD:** M1.5 goes into PRD v5 (v4 plus the M1.5 scope). Remove "A chat web UI or end-user front end" from section 5 Non-Goals, add M1.5 to section 11 Roadmap, and keep every M1 requirement unchanged. New requirements get new IDs.
- **Path:** Gate 1 (PRD v5), then Design with new ADRs only for what M1.5 adds (for example how the UI is served and the front-end stack). ADR-0001 to ADR-0007 stay accepted unless an ADR needs a short amendment, which goes to Gate 2. Then Build, Harden and Release-ready for the M1.5 scope, with the same quality gate, leanness rubric and D1-D10. Release-ready for M1.5 ends with `## Loop Signal: done`; M2 still needs its own Cycle Override.
- **Lean (D3):** prefer no new runtime dependency and no new service or host. A front-end build toolchain or framework needs a one-line reason in an ADR.

### PRD v5 answers (Gate 1, 2026-11-21)

- **Gate 1 decision: PRD v5 approved.** Product-manager: mark it `Approved v5`, fold the answers below into the document (close OQ-11 to OQ-17), and do not open a new version for these clarifications. Then Design for M1.5 starts: the architect goes first, and the security-engineer reviews per the M1.5 definition.
- **OQ-11:** (a) the key is kept in page memory only.
- **OQ-12:** (a) no browser history.
- **OQ-13:** (b) a safe markdown subset, raw HTML shown as text, no syntax highlighting.
- **OQ-14:** (a) auto-retry only while readiness says the model is waking; then a manual Retry.
- **OQ-15:** (a) the gateway serves the UI under one fixed path.
- **OQ-16:** (c) a clear "this conversation is too long, start a new chat" message, plus a one-click "continue with recent turns only" option that drops the oldest turns to fit and shows a visible note that earlier turns were left out. Nothing is stored.
- **OQ-17:** (a) admin (P0) chats stay stored for 30 days under M1 retention, and the UI data notice says so.
- **Manual browser checklist (FR-50):** I run it at first deploy of M1.5, like SM-8 and NFR-16. It does not block M1.5 Release-ready. Agents write the checklist and mark it as a human runbook step.
- **Hebrew / right-to-left (Should, for Design):** support Hebrew and mixed Hebrew/English text (for example per-message automatic direction) only if it is low effort and low risk. If it is not, record why in the M1.5 ADR and skip it.
- **Short conversations (A-13):** accepted for M1.5 as a known limit. Any context or slot tuning happens later by configuration only, after deployment (as AD-9 says).

### M1.5 Gate 2 answers (2026-11-21)

- **Gate 2 decision: M1.5 design approved**, on the condition below. Architect: mark ADR-0008 and ADR-0009 `Accepted`. Build for M1.5 may start in the same cycle, once the condition is met.
- **Condition (security review, AP1):** the architect applies R-S-1, R-S-2 and R-S-3 as the security-engineer wrote them, before or at the start of Build: the admin notice says messages and answers are stored (R-S-1); the notice uses the configured P0 retention days from the server, not a fixed "30 days" (R-S-2); before each automatic retry the page fetches readiness again, continues only on exactly `waking` or `ready`, fails closed on any other or unreadable state, and stops after about 5 retries per send (R-S-3). For R-S-4 to R-S-13, the architect accepts or rejects each once with a one-line reason; accepted items are built in U1 to U6. No further human gate round is needed for these.
- **GQ-M1 (ADR-0008):** (a) the gateway serves a fixed in-memory file list under `/chat`.
- **GQ-M2 (ADR-0009):** (a) plain HTML/CSS/JS modules, an in-house safe markdown renderer, no build step. The content security policy (no inline script, no `eval`, Trusted Types) is the main protection and must not be weakened.
- **GQ-M3 (FR-53):** (a) include Hebrew/RTL via `dir="auto"`.
- **GQ-M4:** (a) the one-line amendment notes on ADR-0005 (the UI adds no runtime dependency) and ADR-0006 (`x-lls-tier` header on `GET /v1/models`) are accepted.
- **Assumed decisions AD-66 to AD-70:** confirmed (`/chat` with `UI_ENABLED` default on is accepted: the page holds no data and every API call still needs a key).

### PRD v6 answers (Gate 1, 2026-11-21)

- **Gate 1 decision: PRD v6 is not approved.** Product-manager: write PRD v7 per the answers below and the revised D9 (O9). v6 misread "agentic application support" as the service running agents and tools. The service serves agentic apps; the apps run the agents.
- **Scope principle:** applications own the agent loop, the tools and any multi-agent orchestration. The service runs no agent loops and implements no tools, for any tier.
- **OQ-18 (split):** the v6 M2a, revised by these answers, is now M2. Everything else from v6 (M2b, and what these answers remove) is tentative M3, archived in `docs/archive/m3-candidates.md` and re-evaluated after M2 ships. No M2a/M2b split.
- **M2 scope (v7):**
  - Feature switches, off by default (FR-54). With all switches off, M1 and M1.5 behavior holds unchanged.
  - OpenAI-compatible tool calling, client-run tools only (FR-60), for P0 and P1 (OQ-19: a): the model returns tool calls, the app runs the tools and sends the results back in its next request.
  - Server-side conversation history for all tiers (FR-57, FR-58): the app can send only the new turn, including its `role: tool` results, and the service supplies the earlier turns. Create, add a turn, list, read and delete, each key seeing only its own sessions. The main purpose is KV-cache reuse on the engine.
  - KV-cache reuse: rely on llama.cpp's built-in prefix caching and similarity-based slot selection (architect verifies against the pinned engine build and its docs, cited with date). The service builds prompts from stored history identically every time and trims long sessions so the cached prefix survives (for example in large chunks, or with `--cache-reuse`). Explicit slot affinity (`id_slot`) is an extension point, built only if the first-deploy measurement shows a poor hit rate. The architect also checks whether the Qwen3 chat template (dropping earlier thinking text) breaks prefix reuse, and estimates the realistic hit rate at Design (engine sleep and slot pressure clear the cache); that is accepted as a design matter.
  - `session_id` stored on request metadata for per-session cost roll-up (FR-56), stored as sent for every tier (the P1 keyed hash is no longer needed, since P1 history is stored).
  - Chat UI history for all tiers (OQ-25: a): saved automatically as sessions, with reopen, continue, delete one and delete all (confirmed); the data notice states the tier's retention days from the server.
  - Engine context (OQ-24: a): after the first-deploy measurement, 4 slots x 16,384 (config B in `docs/context-tuning.md`), fallback C. In M2, the engine entrypoint reads the slot count and context size from env passed by the gateway, so tuning is configuration only (A-13).
  - Tests and docs (FR-75, FR-76), on the GPU-less Mac with the mock engine.
- **Removed from M2, moved to tentative M3:** built-in local tools (FR-62), service-run agent runs, limits, progress, pause and resume (FR-63 to FR-67), the server-run tool allow-list (FR-61), web search (FR-69), fetch page (FR-70), MCP (FR-71), multi-agent (FR-72), memory notes (FR-59), UI tool display (FR-74). App-owned tools may run on the server in M3 only via MCP. OQ-20, OQ-21, OQ-22 (memory notes) and OQ-23 move to M3 unanswered. Keep requirement text that is still needed for M2 (for example the untrusted-data rules of FR-68 as they apply to stored history and tool results) and rework NFR-22 to NFR-26 and SM-11 to SM-15 to fit: no service-run loops, an SM-11 replay harness that drives its own loop against the service.
- **Retention (all tiers):** with the sessions switch on, conversation content is kept 30 days by default for every tier, configurable per tier in the tier file (0 to 90; 0 turns storage off for that tier). This replaces the P1 "content is not stored by the service" promise when sessions are on: remove the fixed P1 `content_days` = 0 startup refusal (AD-32) behind the switch, and update the invited-user onboarding, API reference, UI notice and the affected M1/M1.5 requirement wording through the M2 precedence table. Every user can delete their own sessions at any time. Metadata stays 30 days for every tier.
- **Reviews for v7:** architect (feasibility against the accepted ADRs, KV-cache reuse and trimming, engine env settings) and security-engineer (P1 content now stored, session access per key, deletion, retention), one round each on the changed sections (AP2).
- **Deploy findings OQ-A to OQ-G and the assumed-decision brief (AD-1 to AD-80):** not answered here; I review them separately. They do not block v7.

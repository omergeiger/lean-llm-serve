## Standing Directives

D1. Local only. Never use cloud credentials, and never run cloud CLIs or IaC in a way that creates, changes or bills resources. Deployment is a human step from `projects/lean-llm-serve/deploy/RUNBOOK.md`.
D2. Open-weight models only: models whose weights are publicly downloadable under a license that allows this use. Never proxy to closed-model APIs.
D3. Keep it lean: the fewest moving parts that meet the goal. Every new runtime dependency or service needs a one-line reason in an ADR. No Kubernetes, service mesh or managed ML platform unless I approve.
D4. Two approval gates. No design work starts until I approve a specific PRD version in `## Answers`. No build work starts until I answer every design decision and approve the design. Any change to the PRD's scope needs my approval again.
D5. I make the open decisions: hosting provider, inference engine, model(s), priority policy, auth, cost limits and language/stack. Propose them through the PRD or ADRs and Open Questions, and don't build past an undecided one.
D6. Never commit secrets, keys or tokens. Configure through environment variables and keep a committed `.env.example`.
D7. Local tests must run on this Mac without a GPU (mock engine or a tiny model). Downloading any model weights over 2 GB needs my approval. Model weights never go inside this repo: use the engine's default cache (for example `~/.ollama`, `~/.cache/huggingface`) or `~/.cache/lean-llm-serve/models/`, configured through an env var listed in `.env.example`.
D8. Reference use cases are read-only: `DebatingAgents`, `TextAuditAI` and `EnglishUnseenTutorAgent`. Read their docs (and code if a doc is unclear) only to learn the intended workloads for the PRD and the design. Never write, run, install, build or run git commands in them. Never open `.env*` files (other than `.env.example`), keys, `node_modules/`, `venv/` or `dist/`. Don't copy their code or private content verbatim into this repo. Summarize the use case instead.
D9. Milestones: M1 is LLM serving only. M2+ is agentic application support (memory, tool calls including web search, local tools and MCP, and multi-agent), with TextAuditAI's agentic version as the first target. The PRD must state both milestones clearly. M1 design choices must not block M2, but M2 features are not built until I approve an M2 PRD revision. Leave extension points, not implementations.
D10. No system-wide changes on this Mac without my approval. Not allowed unless I approve it in `## Answers`: `brew install/upgrade/uninstall`, global package installs (`npm -g`, `pipx`, `uv tool install`, `pip` outside a project virtual environment), `curl | sh`-style installers, starting or registering background services or daemons, and editing shell profiles or global config (for example `git config --global`, anything under `~/.claude`). Allowed without approval: project-local environments inside `projects/lean-llm-serve/` (venv, node_modules), building and running Docker images and containers when Docker is already running, model downloads within D7, and running the project's own processes for tests and smoke checks (stopped before the cycle ends). System services are not allowed without approval (for example `brew services`, `launchctl`, a persistent `ollama serve`). If work needs a missing tool or a stopped service (for example the Docker daemon), raise it as an Open Question naming the exact command for me to run, and work on something else.

## Cycle Overrides

<!-- One-off instructions, numbered O1, O2, ...; supersede consensus Next Action. Remove when satisfied. -->

O1. Cycles 5 and 6 failed (`fail:unchanged`): a framework bug ran the architect in the background and killed it before it wrote any file. That bug is fixed. The architect's research from both cycles was recovered into `auto-outputs/lean-llm-serve/docs/cycle-0006-recovered-architect-research.md` (65 excerpts of pages and searches it read). Orchestrator: pass that path to the architect in this cycle's task. Architect: read it first and reuse it to avoid repeating searches. Treat it as unverified leads: re-check any price or figure you rely on and state the date checked. Then carry out the "Gate 2 answers, round 1" work. Do not try to read the raw transcripts under `~/.claude`.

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

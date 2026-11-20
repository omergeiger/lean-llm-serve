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

> ⚠️ TEMPORARY - /adapt proposal for review only. Not authoritative; not committed.
> This file is deleted automatically once you approve. Edit it or reply with fixes, then tell /adapt to proceed.

# /adapt proposal - lean-llm-serve (rev 5: anti-ping-pong rules)

## Project

- **Slug:** `lean-llm-serve`
- **Domain & purpose:** Define, design and build a slim, cloud-hostable service that serves open-weight LLMs over an HTTP API. It is for the owner's use first but also open to other users, and a priority queue decides the order requests run in. The team writes a PRD, designs the service and builds it, testing everything locally. It then hands over a deploy runbook that the human runs. Two human approval gates come first: the PRD, then the design.

## Roadmap: milestones

- **Milestone 1 (M1) - LLM serving (this run's build target):** serve open-weight LLM calls over an HTTP API, with priority queueing, auth and cost limits. The three reference use cases today need only LLM calls, so M1 is enough to serve them.
- **Milestone 2 (M2) and later - agentic application support (the direction):** the server grows into a backend for agentic applications. That means memory management (conversation and session state, longer-term memory), tool calling (web search, local tools, MCP servers), multi-turn agent loops and multi-agent setups. The first agentic target is **TextAuditAI**, extended into an agentic, multi-turn text-improvement system that may have several agents and use tools.

How this shapes the run:
- The PRD states both milestones explicitly. M1 gets full requirements. M2+ gets a roadmap section with a capability list and the TextAuditAI agentic scenario, but no detailed requirements yet.
- The design and ADRs build only M1. Each ADR includes an "M2 impact" note that answers two questions. Does this choice block or ease memory, tool calls, MCP or multi-agent later? Is a cheap extension point worth leaving now? Being forward-compatible is a design criterion. Building M2 features early is not allowed (D9).
- The phases below (Define to Release-ready) cover M1. When M1 is release-ready the loop signals `done`. You then start M2 with a Cycle Override, which runs a new Define phase: a PRD revision for M2 that goes through Gate 1 again, then Gate 2.

## Reference use cases (read-only)

Three of the owner's existing projects show the workloads the service should support. Agents read them only to understand those use cases. They are inputs to the PRD (Define phase) and to the architect's design and ADRs (Design phase). They are not code to copy or modify.

| Project | What it is | Workload it shows | Read |
|---|---|---|---|
| `DebatingAgents` | React/Vite multi-persona debate simulator, run turn by turn with a moderator | Many short, multi-turn persona chats driven by a user. Latency matters per turn. Long system prompts. | `CLAUDE.md`, `plan.md` |
| `TextAuditAI` | Web/server app that rewrites text as separate, justified edits | One-shot requests that need reliable structured (JSON) output. Inputs can be medium-length. | `docs/product_requirements.md`, `docs/architecture.md` |
| `EnglishUnseenTutorAgent` | Python/LangGraph ESL tutor: passages, questions, graded feedback | Agent-graph workflow with several model calls per session. Generates passages and grades answers. | `README.md`, `CLAUDE.md`, `SETUP_GUIDE.md` |

How they're used:
- **Product-manager:** the PRD gets a "Reference use cases" section. For each app it covers the request pattern, the latency it can tolerate, output-format needs, volume, and what a fitting priority tier is. Requirements (FR/NFR) trace back to those use cases where relevant.
- **Architect:** each ADR states which reference use cases it serves or hurts. This matters most for the API shape (how easily these clients could switch to it), structured-output support, model size versus quality, and how the queue handles interactive versus batch traffic.
- **Other roles:** only if the orchestrator passes along a specific need. By default they rely on the PRD and design.
- For M2 planning, TextAuditAI is the main reference. The PRD roadmap and the architect's "M2 impact" notes reason about its planned agentic version: multi-turn improvement, possibly several agents, and tools such as web search, local tools and MCPs.
- All three apps call Claude today. The PRD should say what they would need to run against an open-weight backend, but it must not plan changes to those repos.

## Sub-agents (squad)

| Slug | Responsibility |
|---|---|
| `product-manager` | Owns the PRD: objective, target users, scope and non-goals, user stories, functional and non-functional requirements, success metrics, and product-level policy (who gets access, what priority tiers mean to users, usage and cost limits as product rules). Revises the PRD from human feedback until it is approved, and later checks that the build still matches it. |
| `architect` | Owns the technical design: `docs/design.md` plus decision records for each technical choice, each traced to PRD requirements. Turns approved decisions into the implementation plan. |
| `backend-engineer` | Builds the service: the HTTP API, the priority queue and scheduler, the inference-engine adapter (plus a mock engine for tests) and unit/integration tests. |
| `infra-engineer` | Owns packaging and deployment artifacts: Dockerfile, local compose setup, IaC for the chosen provider (written, never applied), cost guardrails and the human-run deploy runbook. |
| `security-engineer` | Covers auth (API keys/users), mapping users to priority tiers, rate limits and quotas, abuse protection, secret handling and threat-model notes. Reviews any change that touches auth or the public surface. |
| `qa-reviewer` | Gatekeeper: runs the test gate, load-tests the queue locally, scores changes against the leanness rubric, checks that PRD acceptance criteria are covered, and has the final say on whether work is "done" or a phase can advance. |
| `docs-writer` | Writes the project README, API reference, operator guide and onboarding guide for outside users. Keeps the docs in sync with the code. |

## Phases, gates and delegation strategy

1. **Define** - The product-manager drafts `docs/prd.md` using `loop-plugin:prd-format`. The architect and security-engineer may review it for feasibility and abuse risks, but the PM owns the content. Product-level questions that only you can answer (for example, who "others" are, or what makes one request higher priority than another) go in the PRD's Open Questions and in consensus `## Open Questions`.
   **Gate 1 - PRD approval:** the PM sets the PRD status to `Awaiting approval`, the cycle adds an Open Question "Approve PRD vN?", and the cycle ends with `## Loop Signal: block - awaiting PRD approval`. If you write feedback in `## Answers`, the PM revises and asks again. **Advance** only when `## Answers` explicitly approves a specific PRD version (for example, "PRD v2 approved"). The PM then marks the PRD `Approved vN`.
2. **Design** - The architect drafts `docs/design.md` and one ADR for each open technical decision: hosting provider, inference engine, model(s), queue/scheduling mechanism, auth mechanism, cost-control mechanism, and language/stack. The security and infra engineers add input on their parts. Each ADR cites the PRD requirements it serves. Every decision gets an Open Question.
   **Gate 2 - Design approval:** the cycle ends with `## Loop Signal: block - awaiting design decisions`. **Advance** only when every decision is answered in `## Answers` and you explicitly approve the design. The ADRs are then marked Accepted.
3. **Build** - The backend, infra and security engineers build the MVP against the accepted ADRs and the approved PRD scope. The MVP is the API, priority queue, engine adapter, mock engine, auth, Dockerfile and a local run. The QA reviewer checks every cycle's code changes. **Advance** when the quality gate passes on the full MVP and the service runs end to end locally.
4. **Harden** - Local load testing of the queue (priority fairness, starvation, backpressure), a security review, cost guardrails in the IaC, and the docs. **Advance** when QA signs off on the gate, the leanness rubric and the PRD acceptance criteria, and the docs are complete.
5. **Release-ready** - The PM checks the delivered work against the PRD. Then a final review of the deploy runbook (human-run), the README and the onboarding guide. Write `## Loop Signal: done`.

Delegation rules:
- At most 3 sub-agents per cycle.
- In Define the PM runs first; at the start of every later phase the architect runs first.
- Any cycle that changes code includes `qa-reviewer` after the engineers.
- Any change to auth, the public API or the quota logic also includes `security-engineer`.
- `docs-writer` joins once the API surface is stable (late Build), and in Harden and Release-ready.
- Scope changes after Gate 1 go through the PM as a PRD revision, and the new version needs your approval again.
- Engineers never build past an unapproved PRD or a Proposed ADR. If a cycle needs one, it raises an Open Question and works on something else.

Anti-ping-pong rules (PM and architect, and any reviewer and author):
- **AP1 - One owner, one reply.** The PM owns the PRD; the architect (and the security engineer) only advise. Each reviewer reviews a given PRD version once. The PM accepts or rejects each comment with a one-line reason in the PRD changelog, and a rejected comment is not raised again.
- **AP2 - Cap of 2 review rounds.** A PRD gets at most 2 reviewer rounds before Gate 1. After the second round, every unresolved disagreement becomes an Open Question that states both positions (PM's and the reviewer's), and the PRD goes to Gate 1 anyway. You break the tie.
- **AP3 - No pushback through rewrites after Gate 1.** If the architect finds an approved PRD requirement infeasible or too costly during Design or later, it does not ask the PM to rewrite. It raises a "PRD change request" Open Question with its design options and keeps working on the parts that aren't affected. You decide, and only then does the PM revise the PRD (which goes back through Gate 1).
- **AP4 - Visible counter and escalation.** `## Team State` keeps a `Review ledger`: the current PRD version, the review round, and open disputes, each with an ID and the cycle it was first raised. If the same dispute is still open after two cycles in a row, the orchestrator must end the cycle with `## Loop Signal: block - PM/architect dispute: <topic>`. A new version number doesn't count as progress if the same dispute is still open.
- **AP5 - Same rules for ADRs.** For ADRs the architect is the owner and the PM, security engineer or infra engineer are reviewers. AP1-AP4 apply in the same way.

## Deliverables (`projects/lean-llm-serve/`)

```
README.md               # what it is, quick start
docs/prd.md             # product requirements (versioned, approval status in header)
docs/design.md          # architecture overview
docs/adr/NNNN-<slug>.md # one per technical decision
docs/api.md             # API reference
docs/operator-guide.md  # running and administering it
docs/onboarding.md      # for outside users: getting a key, priorities, limits
src/                    # service code (layout set by the stack ADR)
tests/                  # unit, integration and load tests
deploy/                 # Dockerfile, compose, IaC (never applied by agents), RUNBOOK.md
.env.example            # config keys, no values
```

## Skills (`loop-plugin:<name>`)

- **`prd-format`** - the PRD template and approval protocol:
  - **Sections:** a header with version, status (Draft / Awaiting approval / Approved vN) and date. Then Objective, Target users and personas, Reference use cases (one subsection per D8 project: request pattern, latency tolerance, output format, volume, proposed priority tier), Scope, Non-goals, User stories, Functional requirements (numbered FR-n), Non-functional requirements (NFR-n: latency, throughput, footprint, cost), Priority and access policy, Success metrics, Roadmap (M1 = LLM serving, in scope; M2+ = agentic support: memory, tool calls, web search, local tools, MCP, multi-agent, with the TextAuditAI agentic scenario; listed as direction, not requirements), Assumptions, and Open questions.
  - **Rules:** the version goes up on every revision, and there is a changelog.
  - **Review protocol (AP1-AP2):** a "Review log" table lists each comment with its reviewer, PRD version, Accepted/Rejected status and a one-line reason. There is at most one review per reviewer per version and at most 2 rounds before Gate 1. When the cap is reached, the open items are listed under "Disputed - for human decision" with both positions.
- **`decision-record`** - the ADR template: Context, PRD requirements served, Reference use cases affected, M2 impact (what it blocks or eases for memory, tools, MCP and multi-agent, and any cheap extension point), Options (each with footprint, monthly cost estimate, ops burden and lock-in), Recommendation, Status (Proposed/Accepted/Superseded) and Human decision ref. Used by the architect, and by any role that proposes a decision.
- **`leanness-rubric`** - a 0-2 scored checklist covering dependency count and justification, number of moving parts or processes, image size, idle cost, and config surface. A ban list (Kubernetes, service mesh, managed ML platforms) applies unless an Accepted ADR allows it. The QA reviewer scores each change, and the architect checks each ADR against it.
- **`quality-gate`** - the protocol QA runs before anything is marked done or a phase advances: tests pass, lint is clean, a secret scan is clean, a local smoke test against the mock engine passes, there are no cloud-mutating commands or credentials in the code or scripts, the docs are updated for any API change, and every PRD requirement in scope has a test or a documented check.

## Starter consensus `## Team State` fields

```
Phase gates: Gate 1 (PRD) = pending | Gate 2 (Design) = pending
Review ledger: PRD v0 (not drafted) | review round 0/2 | open disputes: none
ADR status: none drafted
Build status: not started
```

## Standing directives (`human_directives.md`)

- **D1.** Local only. Never use cloud credentials, and never run cloud CLIs or IaC in a way that creates, changes or bills resources. Deployment is a human step from `deploy/RUNBOOK.md`.
- **D2.** Open-weight models only: models whose weights are publicly downloadable under a license that allows this use. Never proxy to closed-model APIs.
- **D3.** Keep it lean: the fewest moving parts that meet the goal. Every new runtime dependency or service needs a one-line reason in an ADR. No Kubernetes, service mesh or managed ML platform unless I approve.
- **D4.** Two approval gates. No design work starts until I approve a specific PRD version in `## Answers`. No build work starts until I answer every design decision and approve the design. Any change to the PRD's scope needs my approval again.
- **D5.** I make the open decisions: hosting provider, inference engine, model(s), priority policy, auth, cost limits and language/stack. Propose them through the PRD or ADRs and Open Questions, and don't build past an undecided one.
- **D6.** Never commit secrets, keys or tokens. Configure through environment variables and keep a committed `.env.example`.
- **D7.** Local tests must run on this Mac without a GPU (mock engine or a tiny model). Downloading any model weights over 2 GB needs my approval.
- **D8.** Reference use cases are read-only: `DebatingAgents`, `TextAuditAI` and `EnglishUnseenTutorAgent`. Read their docs (and code if a doc is unclear) only to learn the intended workloads for the PRD and the design. Never write, run, install, build or run git commands in them. Never open `.env*` files (other than `.env.example`), keys, `node_modules/`, `venv/` or `dist/`. Don't copy their code or private content verbatim into this repo. Summarize the use case instead.
- **D9.** Milestones: M1 is LLM serving only. M2+ is agentic application support (memory, tool calls including web search, local tools and MCP, and multi-agent), with TextAuditAI's agentic version as the first target. The PRD must state both milestones clearly. M1 design choices must not block M2, but M2 features are not built until I approve an M2 PRD revision. Leave extension points, not implementations.

## config.yaml

```yaml
active_project: lean-llm-serve
squad: [product-manager, architect, backend-engineer, infra-engineer, security-engineer, qa-reviewer, docs-writer]
single_cycle: true
loop_interval_seconds: 30
git_sync: true                # commit + push to origin (private) before and after each cycle
model: claude-sonnet-5-5      # unchanged
cycle_timeout_seconds: 1800   # unchanged
verbosity: true               # keep the full stream-json transcript per cycle (logs/ is gitignored, local only)
max_cycle_logs: 50            # unchanged
```

## .gitignore (backstop for git_sync)

git_sync stages everything with `git add -A` and pushes. Add these rules so an agent-created env file can never be pushed (they only add ignores and expose nothing):

```
# Env files - never committed (git_sync stages everything)
.env
.env.*
!.env.example
```

## Concerns / risks

1. **D1 is enforced by the prompt, not technically.** Loop cycles run with `bypassPermissions`. Run `loop.py` from a shell with no cloud credentials or provider CLIs logged in (or one with a read-only profile) so a mistake can't spend money.
2. **Gates end in a block, and that's intended.** Define and Design each end with `Loop Signal: block` until you answer in `## Answers`. Expect a few short cycles at each gate while the PRD and design go back and forth.
3. **Who decides what.** Priority policy, access and cost limits are product rules: the PM proposes them in the PRD and you approve them at Gate 1. How they are implemented (queue mechanism, auth mechanism, budget enforcement) is technical: the architect proposes it in ADRs and you approve it at Gate 2.
4. **Cost per cycle.** Seven roles is a lot. The cap of 3 per cycle keeps each run bounded.
5. **Local engine vs. cloud engine.** Likely GPU engines (for example vLLM) don't run on macOS. Local tests depend on the mock engine or a small llama.cpp/Ollama-class model, so engine-specific behavior is only tested on the human-run deploy.
6. **Upstream merges.** This adapts on `main` of the private repo. Later `git merge upstream/main` runs may conflict in `PROMPT.md` and `config.yaml`. Resolve them by keeping the project versions.
7. **Reference repos are protected by the prompt only.** The three repos sit outside this repo, and D8 is enforced only through the prompt, because agents could technically write to them. DebatingAgents holds a real `.env` with an API key. D8 forbids opening it, but the safest setup is that the loop's shell can't read it at all. Commit or stash anything pending in those repos before running cycles, so a stray write would show up in `git status` there.
8. **The apps use Claude today.** Their quality expectations come from Claude models. The PRD should set realistic quality targets for open-weight models of the size you can afford, and that's probably the biggest product question for Gate 1.
9. **Leanness vs. agentic ambitions.** M2 pulls toward state, tool execution and sandboxing, which is the heavy-platform territory D3 warns against. The rubric and D9 keep M1 lean, but expect the M2 PRD to bring up questions like "how much agent runtime belongs in the server and how much in the client app". That's worth settling at the M2 Gate 1.
10. **git_sync commits everything.** Each cycle commits and pushes the whole working tree to `origin`, including anything you have uncommitted. Keep unrelated edits off `main` while the loop runs. Verbose transcripts stay local (`auto-outputs/*/logs/` is ignored), but they can be large. `max_cycle_logs: 50` limits how many are kept.
11. **Opening it to others later.** The service code lives under `projects/lean-llm-serve/`. If you later publish the service itself, it may be cleaner to split that folder into its own repo.

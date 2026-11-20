## Standing Directives

D1. Local only. Never use cloud credentials, and never run cloud CLIs or IaC in a way that creates, changes or bills resources. Deployment is a human step from `projects/lean-llm-serve/deploy/RUNBOOK.md`.
D2. Open-weight models only: models whose weights are publicly downloadable under a license that allows this use. Never proxy to closed-model APIs.
D3. Keep it lean: the fewest moving parts that meet the goal. Every new runtime dependency or service needs a one-line reason in an ADR. No Kubernetes, service mesh or managed ML platform unless I approve.
D4. Two approval gates. No design work starts until I approve a specific PRD version in `## Answers`. No build work starts until I answer every design decision and approve the design. Any change to the PRD's scope needs my approval again.
D5. I make the open decisions: hosting provider, inference engine, model(s), priority policy, auth, cost limits and language/stack. Propose them through the PRD or ADRs and Open Questions, and don't build past an undecided one.
D6. Never commit secrets, keys or tokens. Configure through environment variables and keep a committed `.env.example`.
D7. Local tests must run on this Mac without a GPU (mock engine or a tiny model). Downloading any model weights over 2 GB needs my approval.
D8. Reference use cases are read-only: `DebatingAgents`, `TextAuditAI` and `EnglishUnseenTutorAgent`. Read their docs (and code if a doc is unclear) only to learn the intended workloads for the PRD and the design. Never write, run, install, build or run git commands in them. Never open `.env*` files (other than `.env.example`), keys, `node_modules/`, `venv/` or `dist/`. Don't copy their code or private content verbatim into this repo. Summarize the use case instead.
D9. Milestones: M1 is LLM serving only. M2+ is agentic application support (memory, tool calls including web search, local tools and MCP, and multi-agent), with TextAuditAI's agentic version as the first target. The PRD must state both milestones clearly. M1 design choices must not block M2, but M2 features are not built until I approve an M2 PRD revision. Leave extension points, not implementations.

## Cycle Overrides

<!-- One-off instructions, numbered O1, O2, ...; supersede consensus Next Action. Remove when satisfied. -->

## Answers

<!-- Responses to Open Questions from consensus.md. Gate approvals must name the exact version, e.g. "PRD v2 approved". -->

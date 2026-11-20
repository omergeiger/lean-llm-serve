---
name: decision-record
description: ADR template and review protocol for lean-llm-serve technical decisions. Apply when the architect writes or revises an ADR in docs/adr/, when other roles review one, and when the orchestrator turns ADRs into Gate 2 questions.
---

# decision-record - Architecture Decision Record

Every technical decision is recorded the same way, with options, cost, leanness, use-case fit and M2 impact. That way the human can decide quickly and nobody re-argues it later.

## Template

File: `projects/lean-llm-serve/docs/adr/NNNN-<kebab-slug>.md`, where NNNN is zero-padded and goes up one per ADR (never reused).

```markdown
# ADR-NNNN: <decision title>

| Status | Date | Human decision ref |
|---|---|---|
| Proposed / Accepted / Superseded by ADR-MMMM | YYYY-MM-DD | <Answers entry, or "pending"> |

## Context
<the problem; constraints; why it must be decided now>

## PRD Requirements Served
<FR-n / NFR-n list, from PRD vN>

## Reference Use Cases Affected
<DebatingAgents / TextAuditAI / EnglishUnseenTutorAgent: helps / hurts / neutral, one line each>

## Options
### Option A: <name>
- Footprint: <processes, dependencies, image size>
- Monthly cost estimate: <idle / typical, with assumptions>
- Ops burden: <what the owner must run or maintain>
- Lock-in: <how hard it is to switch away>
- Leanness rubric: <score / max>
### Option B: ...
### Option C: ... (2-4 options; include the simplest viable one)

## M2 Impact
<does each option block or ease memory, tool calls (web search, local tools, MCP), and multi-agent support?
cheap extension point worth leaving now (yes/no, what)? Do NOT implement M2 features.>

## Recommendation
<option + 2-3 sentence rationale>

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|

## Disputed - for Human Decision
<topic; state (arguing|escalated|closed); architect position; reviewer position; first raised in cycle N. Or "(none)">

## Decision
<filled only after the human decides: chosen option, any conditions>
```

## Rules

- A `Proposed` ADR must not be built on. It becomes `Accepted` only after the human answers it in `human_directives.md` `## Answers`, and the `Human decision ref` must cite that answer.
- To change an accepted decision, write a new ADR and mark the old one `Superseded by ADR-MMMM`.
- **Review protocol (anti-ping-pong):** the architect is the only author. Reviewers (PM, security-engineer, infra-engineer) review a given ADR revision once. The architect marks each comment Accepted or Rejected with a one-line reason, and a rejected comment is not raised again. Before the ADR's first Gate 2 submission there are at most 2 review rounds. After the human sends feedback instead of deciding, the architect revises and reviewers get at most 1 round, commenting only on the sections that changed. Whenever a cap is reached, the open disagreements go to "Disputed - for Human Decision" with state `escalated`, and the ADR goes to Gate 2.

## When to Apply

- **architect:** for every technical decision, at minimum: hosting provider, inference engine, model(s), queue/scheduling mechanism, auth mechanism, cost-control mechanism, and language/stack. A compliant ADR has every section filled, 2-4 options including the simplest viable one, and a scored leanness rubric.
- **reviewers:** when commenting on an ADR.
- **orchestrator:** each `Proposed` ADR becomes one Open Question for Gate 2, with the options and the recommendation.

---
name: decision-record
description: ADR template and review protocol for lean-llm-serve technical decisions. Apply when the architect writes or revises an ADR in docs/adr/, when other roles review one, and when the orchestrator turns ADRs into Gate 2 questions.
---

# decision-record - Architecture Decision Record

Every technical decision is recorded the same way, with options, cost, leanness, use-case fit and M2 impact. That way the human can decide quickly and nobody re-argues it later. ADRs are decision briefs for a busy human: short, comparable at a glance, and never a restatement of the PRD.

## Coverage - which ADRs to write

Before Build, these decision areas must each be covered by an `Accepted` ADR: hosting provider, inference engine, model, queue/scheduling mechanism, auth mechanism, cost-control mechanism (monthly cap, warn threshold, behavior at the cap), and language/stack. They are areas to cover, not a required count of files. Write the fewest ADRs that cover them (typically 3-5):

- **Bundle coupled areas.** When choosing one area constrains another, decide them in one ADR whose options are complete combinations (2-3). Default bundle: hosting + inference engine + model as one "serving stack" ADR, including how idle shutdown (FR-27) works on it. Cost control may join the bundle when its numbers depend only on it.
- **Confirm ADRs for settled areas.** When the human's `## Answers` or the approved PRD already fix an area, write a `confirm` ADR instead of inventing alternatives: cite the answer, state the approach, and recommend confirming it. Use a full ADR only where real alternatives remain.
- **Not every detail is an ADR.** A detail with one obvious lean answer and no cost, lock-in or M2 impact goes in `design.md`. Each new runtime dependency still gets its one-line reason (D3), listed in the language/stack ADR.

## Template

File: `projects/lean-llm-serve/docs/adr/NNNN-<kebab-slug>.md`, where NNNN is zero-padded and goes up one per ADR (never reused).

```markdown
# ADR-NNNN: <decision title>

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed / Accepted / Superseded by ADR-MMMM | full / confirm | <e.g. hosting, engine, model> | YYYY-MM-DD | <Answers entry, or "pending"> |

## Context
<2-4 bullets: the problem, the binding constraints, why decide now. Cite PRD/Answers; do not restate them.>

## PRD Requirements Served
<one line: FR-n / NFR-n list, from PRD vN>

## Reference Use Cases Affected
<one line each: DebatingAgents / TextAuditAI / EnglishUnseenTutorAgent: helps / hurts / neutral, with a few-word reason>

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: <name> | <short> | <$ / $> | <short> | <low/med/high> | <n> |
| B: <name> | ... | ... | ... | ... | ... |

- **A:** <at most 2 lines: what it is, the key tradeoff, cost assumptions>
- **B:** ...

<full ADR: 2-4 options including the simplest viable one. confirm ADR: the one confirmed option only.>

## M2 Impact
<1-3 bullets: does any option block or ease memory, tool calls (web search, local tools, MCP) or multi-agent support? Cheap extension point worth leaving now (yes/no, what)? Do NOT implement M2 features.>

## Recommendation
<option + at most 3 sentences of rationale>

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|

## Disputed - for Human Decision
<topic; state (arguing|escalated|closed); architect position; reviewer position; first raised in cycle N. Or "(none)">

## Decision
<filled only after the human decides: chosen option, any conditions>
```

## Rules

- **Length:** about one page per full ADR (roughly 500 words; up to 1.5 pages for a bundled ADR), and under 20 lines for a confirm ADR. Bullets and tables, not prose. Put deep detail (benchmarks, pricing tables, sizing math) in `design.md` and link to it.

- A `Proposed` ADR must not be built on. It becomes `Accepted` only after the human answers it in `human_directives.md` `## Answers`, and the `Human decision ref` must cite that answer.
- To change an accepted decision, write a new ADR and mark the old one `Superseded by ADR-MMMM`.
- **Review protocol (anti-ping-pong):** the architect is the only author. Reviewers (PM, security-engineer, infra-engineer) review a given ADR revision once. The architect marks each comment Accepted or Rejected with a one-line reason, and a rejected comment is not raised again. Before the ADR's first Gate 2 submission there are at most 2 review rounds. After the human sends feedback instead of deciding, the architect revises and reviewers get at most 1 round, commenting only on the sections that changed. Whenever a cap is reached, the open disagreements go to "Disputed - for Human Decision" with state `escalated`, and the ADR goes to Gate 2.

## When to Apply

- **architect:** for every technical decision, covering every decision area listed under Coverage. A compliant full ADR has every section filled, 2-4 options including the simplest viable one, each option scored on the leanness rubric, and stays within the length rule. A compliant confirm ADR cites the human answer it confirms and scores its one option.
- **reviewers:** when commenting on an ADR. Comments are one line each.
- **orchestrator:** each `Proposed` ADR becomes one Open Question for Gate 2, kept short: the decision, the options by letter with a few words each, and the recommendation. A confirm ADR becomes a yes/no question ("Confirm <approach>?").

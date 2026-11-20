---
name: prd-format
description: PRD template, versioning and review protocol for lean-llm-serve. Apply when the product-manager drafts or revises docs/prd.md, when the architect or security-engineer reviews it, and when the orchestrator decides whether the PRD is ready for Gate 1.
---

# prd-format - PRD Template and Review Protocol

This skill fixes the PRD's structure, versioning and review rules. That keeps Gate 1 approvals unambiguous and stops the PM and reviewers from getting stuck in revision loops.

## Template

`projects/lean-llm-serve/docs/prd.md` must have exactly these sections, in this order:

```markdown
# lean-llm-serve - Product Requirements

| Version | Status | Date |
|---|---|---|
| vN | Draft / Awaiting approval / Approved vN | YYYY-MM-DD |

## 1. Objective
<one paragraph: the problem and the outcome>

## 2. Target Users and Personas
<owner; outside users; what each needs>

## 3. Reference Use Cases
### 3.1 DebatingAgents
### 3.2 TextAuditAI
### 3.3 EnglishUnseenTutorAgent
<each: request pattern; latency tolerance; output format needs; expected volume; proposed priority tier;
what it would need to run on an open-weight backend (no changes to that repo are planned here)>

## 4. Scope (M1)
## 5. Non-Goals
## 6. User Stories
<US-n: As a <persona>, I want <capability> so that <outcome>.>

## 7. Functional Requirements
<FR-n: one testable statement each; cite the use case(s) it serves>

## 8. Non-Functional Requirements
<NFR-n: latency, throughput, footprint, idle and active cost, availability; each measurable>

## 9. Priority and Access Policy
<who can access; tiers and what they mean to users; how a request gets its priority; quotas and usage limits; cost limits as product rules>

## 10. Success Metrics
## 11. Roadmap
### M1 - LLM serving (in scope for this PRD)
### M2+ - Agentic application support (direction, not requirements)
<memory management; tool calls (web search, local tools, MCP servers); multi-turn agent loops; multi-agent setups.
First target: agentic, multi-turn TextAuditAI. Note what M1 must avoid blocking.>

## 12. Assumptions
## 13. Open Questions
<OQ-n: question; 2-3 candidate answers; PM recommendation>

## 14. Review Log
| ID | Reviewer | PRD version | Comment (short) | Decision | Reason |
|---|---|---|---|---|---|

## 15. Disputed - for Human Decision
<D-n: topic; state (arguing|escalated|closed); PM position; reviewer position; first raised in cycle N. Or "(none)">

## 16. Changelog
<vN - YYYY-MM-DD - what changed and why>
```

## Versioning Rules

- Start at v1. Every revision that changes content increases N by 1 and adds a changelog entry.
- Status moves through `Draft`, then `Awaiting approval`, then `Approved vN`. Set `Approved vN` only after the human approves that exact version in `human_directives.md` `## Answers`.
- After approval, any change to the content creates v(N+1) with status `Draft` or `Awaiting approval`, and it needs the human's approval again. Never edit an approved version in place.

## Review Protocol (anti-ping-pong)

1. **One owner.** The product-manager is the only author. Reviewers (architect, security-engineer) only comment.
2. **One review per reviewer per version.** Each comment gets an ID (`R-<reviewer initial>-<n>`) and a row in the Review Log.
3. **One reply.** The PM marks every comment `Accepted` or `Rejected` with a one-line reason. A rejected comment cannot be raised again in a later version unless the PRD text it concerns has changed.
4. **Review round caps.** Before the PRD's first Gate 1 submission: at most 2 review rounds (a round is one pass of reviews on one version). After the human sends feedback instead of approving: the PM revises, and reviewers get at most 1 round on the revised version, commenting only on the sections that changed. Then the PRD goes back to Gate 1. Whenever a cap is reached, every unresolved disagreement is escalated: it moves to section 15 with both positions and state `escalated`, becomes an Open Question, and the PRD goes to `Awaiting approval` anyway. The human breaks the tie.
5. **After Gate 1** a reviewer never asks the PM for a rewrite. They raise a "PRD change request" as an Open Question for the human.

## When to Apply

- **product-manager:** on every draft or revision. A compliant PRD has all 16 sections, a valid version and status header, a changelog entry for the current version and a reply to every review comment.
- **architect, security-engineer:** when reviewing. Compliant reviews are numbered, target one version and stay within the round cap.
- **orchestrator:** before calling Gate 1 (status is `Awaiting approval`, and every comment is answered or listed in section 15), and when it updates the `Review ledger` in consensus `## Team State`.

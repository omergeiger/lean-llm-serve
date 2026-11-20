---
name: leanness-rubric
description: Scored leanness checklist and ban list for lean-llm-serve. Apply when the architect scores ADR options, when the infra-engineer sizes deployment artifacts, and when the qa-reviewer scores each code change.
---

# leanness-rubric - Leanness Scoring

"Slim / lean" is the project's defining constraint. This rubric turns it into a score that every role applies the same way, so it doesn't drift as the code grows.

## Rubric

Score each item 0, 1 or 2. The maximum is 12.

| # | Item | 2 (lean) | 1 (acceptable) | 0 (heavy - flag it) |
|---|---|---|---|---|
| L1 | Runtime dependencies | Each new one has a one-line reason in an ADR, and there's no standard-library or existing alternative | Justified, but an alternative exists | Unjustified, or added for convenience only |
| L2 | Moving parts (processes, services, datastores) | Single service process plus the inference engine | One extra component, justified in an ADR | Two or more extra components, or any unjustified one |
| L3 | Image / artifact size | Close to the base image plus the code (excluding model weights) | Moderate overhead with a documented cause | Bloated (dev tools, caches or unused libraries shipped) |
| L4 | Idle cost | Scales to zero, or near zero when idle | Small fixed idle cost, documented in the RUNBOOK | Large or unknown idle cost |
| L5 | Config surface | A few env vars, all in `.env.example`, with safe defaults | Moderate, documented | Many required knobs, or undocumented config |
| L6 | Scope discipline | Only approved M1 scope; M2 left as extension points | A minor addition beyond the PRD, flagged | Builds unapproved features, or M2 functionality early |

## Ban List

The following are not allowed unless the human has accepted an ADR that explicitly allows them:
- Kubernetes (any distribution), Helm, or a service mesh
- Managed ML or inference platforms (the service should run the engine itself)
- Message brokers or external queues for the M1 priority queue
- Heavyweight frameworks pulled in for a single feature

## When to Apply

- **architect:** score every option in every ADR. Leave rejected options scored as well.
- **infra-engineer:** score L2-L5 for the deployment as written, in your report.
- **qa-reviewer:** score every code change on all six items. Any 0 means the gate is HOLD until it is fixed or justified in an accepted ADR. Report the total and each item.

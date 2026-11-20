## Last Updated
2026-11-20T14:05:01Z

## Current Phase
Design

## What We Did This Cycle
- O1 executed: architect read the recovered research as leads, re-checked prices on 2026-11-20 and reworked ADR-0001 (split hosting W4), ADR-0004 (external cap), design.md, plus small edits to ADR-0002/0003/0005/0006/0007. All ADRs stay Proposed.
- security-engineer did the single AP2 review round on the changed sections: comments S11-S21 (S11 wake correctness and S12 forced-wake abuse are blocking for build), and rewrote threat-model.md for the split topology.
- product-manager drafted PRD v3 (Awaiting approval) with the 9 changes from design.md section 10; CR-1 and CR-2 closed in it.
- Token-shape scan over projects, by-product docs and consensus: clean, no redactions.
- Acknowledged directives: O1, D1, D2, D3, D4, D5, D6, D7, D8, D9, D10

## Key Decisions
- Recommended: W4 split hosting. Free always-on Oracle A1 gateway (API, auth, queue, meter, T1 IP cert) wakes an on-demand RunPod A5000 24 GB pod ($0.27/h) running Qwen3-30B-A3B-Instruct-2507 via llama.cpp, 15 min idle shutdown, 8 h max awake. Est. $1.75 idle, ~$13.90 typical (45 GPU h), 80-120 tok/s (estimate), cold start 1.5-4 min, 4 slots (P1 max 3). Prices checked 2026-11-20.
- Runner-ups: B Oracle + AWS g4dn Spot T4 (~$12.75, 20-40 tok/s, NFR-3 at risk); C all-GCP L4 Spot (~$24, needs billing reopened); D always-on CPU Contabo (~$25, 8-15 tok/s, too slow). $50 buys ~175 A5000 hours.
- External cap: RunPod prepaid credit with auto-pay off, loaded to exactly $20 (worst-case overshoot $0, no extra component); in-service meter is second layer (warn 70%, P1 cut 85%, cap 100%). GCP would need Pub/Sub plus a function, not recommended.
- No CPU fallback model on the gateway during wake (second model is a PRD non-goal; CPU too slow).
- Unverified: GPU tok/s, RunPod API fields, cold start and capacity, Oracle idle-reclaim rule, AWS budget lag, proxy data policy.

## Next Action
Wait for the human to answer GQ-1 to GQ-10, approve or revise PRD v3, and reply "Design approved". Then the architect applies S11-S21 (accept or reject each once) and marks ADRs Accepted, and the phase advances to Build.

## Team State
Waiting on human. No other work can proceed (build needs Accepted ADRs and an approved PRD v3).
Phase gates: Gate 1 (PRD) = awaiting human (v3 submitted; v2 approved earlier) | Gate 2 (Design) = awaiting human
Review ledger: PRD v3 (Awaiting approval) | review round 0/1 (reviewers comment after approval or feedback, changed sections only) | disputes: none. ADRs: round 1/1 used (security S11-S21), architect to answer once after the human's answers | no open disputes
ADR status: ADR-0001 serving-stack = Proposed, ADR-0002 queue-scheduling = Proposed, ADR-0003 auth = Proposed, ADR-0004 cost-control = Proposed, ADR-0005 language-stack = Proposed, ADR-0006 api-shape-streaming = Proposed (confirm), ADR-0007 tiers-retention = Proposed (confirm)
Build status: not started
Last quality gate: not run

## Open Questions
- Approve PRD v3? It changes scope after Gate 1 (two hosts, up to two providers, $20 external cap, 15 min idle release, 5 min cold start, idle cost <= $2/month, 4 slots). Reply "PRD v3 approved" / feedback. Recommend approve.
- GQ-1 (ADR-0001 hosting + engine + model): A) W4: Oracle free gateway + RunPod A5000 on demand, Qwen3-30B-A3B, ~$14 typical, 18.6 GB weight download to the cloud volume (D7); B) Oracle + AWS T4 Spot VM, ~$13, NFR-3 at risk; C) all Google Cloud L4 Spot, ~$24; D) always-on CPU Contabo, ~$25, slow. Note: a RunPod pod is a container, not a VM; B or C if you need a true VM. Recommend A.
- GQ-2 (ADR-0002): confirm 4 slots (P1 at most 3, one reserved for P0), waits unchanged (P0 300 s, P1 120 s)? Yes / change. Recommend yes.
- GQ-3 (ADR-0003): confirm T1 (IP certificate) on the Oracle gateway and a per-wake engine key over RunPod's HTTPS proxy? Yes / T2. Recommend yes.
- GQ-4 (ADR-0004): $20 RunPod prepaid credit with auto-pay off as the external cap (you top up to exactly $20 on the 1st), plus meter (warn 70%, P1 cut 85%, cap 100%), Oracle kept Free Tier only? Yes / change. Recommend yes.
- GQ-5 to GQ-7: stay approved/confirmed (no change).
- GQ-8 (CR-1 wake): W4 with 15 min idle timeout, 5 min cold-start limit, 8 h max awake, or W1 manual? Recommend W4.
- GQ-9 (behavior at cap): at 100% stop the GPU but keep the $0 gateway up refusing all generation with budget_cap_reached, or also power off the gateway (literal A1)? Recommend keep gateway up.
- GQ-10 (fallback): CPU fallback model on the gateway while the GPU wakes? Recommend no.
- GQ-11 (security S12, blocking): limit invited-user wakes: per-key 2 wakes/day and a global P1 awake allowance of about 2 h/day (otherwise one tiny request every 14 min keeps the GPU up and burns the budget)? Yes / change figures. Recommend yes.
- GQ-12 (security S14): accept that RunPod's proxy and the GPU host can read prompts in plaintext, with P1's promise worded "not stored by the service" and a disclosure line in onboarding? Yes / no (then pick a provider with end-to-end TLS, e.g. option B/C). Recommend yes.
- Gate 2 approval: reply "Design approved" once all of the above are answered.

## Loop Signal: block - awaiting PRD v3 approval and design decisions

# ADR-0001: Serving stack - hosting, engine, model and wake behavior

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | full | hosting, engine, model, idle/wake behavior (FR-27, CR-1) | 2026-11-20 | pending (Gate 2 answers round 1: GQ-1 not approved, budget $50 / target $20, GPU stop-on-idle lean, W4 preferred, GCP billing closed) |

## Context
- 3-5 tok/s CPU rejected. Budget up to $50/month, target about $20, money to compute only; VM preferred; lean footprint and portability stand (Gate 2 answers round 1).
- Human prefers W4: a free always-on gateway (API, auth, queue, meter) that wakes a separate GPU engine host on demand through the `Engine` interface, returning `model_warming` (FR-8) while it starts.
- Prices (checked 2026-11-20), tok/s sources, sizing, per-use-case times: [design.md sections 5, 6, 13](../design.md). "Typical" = 45 GPU-awake hours/month.

## PRD Requirements Served
FR-1, FR-3, FR-5, FR-6, FR-8, FR-26, FR-27, FR-30, FR-31, NFR-3, NFR-4, NFR-6, NFR-7, NFR-9 (needs v3 wording), A-4 (PRD v2)

## Reference Use Cases Affected
- DebatingAgents: helps (A) - moderator decision about 2 s warm, streamed turns start under 1 s; first turn after idle waits the cold start.
- TextAuditAI: helps (A) - about 8-20 s warm, inside its 60 s give-up; a call that lands on a cold engine fails its 60 s limit once, then succeeds.
- EnglishUnseenTutorAgent: helps (A) - about 5-8 s per step warm; chained calls keep the engine awake.

## Options
All: llama.cpp `llama-server` (CUDA build on GPU, CPU build on D), SQLite on the gateway, Docker. Model is config only.

| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: W4 - Oracle Always Free gateway + RunPod Secure Cloud RTX A5000 24 GB pod created on wake; Qwen3-30B-A3B-Instruct-2507 Q4_K_M | gateway VM (service) + GPU pod (engine); 2 providers | $1.75 / $13.90 ($20 buys about 67 h) | med: wake can fail if no GPU free in the volume's data center | low (adapter) | 9 |
| B: W4 - Oracle gateway + AWS g4dn.xlarge Spot VM (T4 16 GB), stop/start; Qwen3-8B Q4_K_M | gateway VM + GPU VM; 2 providers | $2.40 / $12.75 ($20 buys about 76 h) | med: Spot capacity, GPU quota request, AWS paid plan | low | 8 |
| C: W4 all-GCP - e2-micro free gateway + g2-standard-4 Spot VM (L4 24 GB); Qwen3-30B-A3B | 2 VMs, one VPC | $5.00+ / $24.15 ($20 buys about 35 h) | med: billing reopen, GPU quota, weakest external cap | low | 8 |
| D: Always-on CPU, fixed-price VPS (Contabo Cloud VPS 12 class, 12 vCPU / 48 GB); Qwen3-30B-A3B on CPU | 1 VM, 2 containers | about $22-28 / same | low | low | 11 |

- **A:** 80-120 tok/s est. (3B-active MoE, 768 GB/s); prepaid credit is a hard cap (ADR-0004); no egress fees. A pod is a container, not a VM. L2 1, L3 1, L5 1. **$50 buys** about 175 h (warm all working day) or an A40 48 GB for a bigger model.
- **B:** true VM, IAM scoped to one instance, native budget stop. T4 20-40 tok/s: 1,500-token TextAuditAI can miss 60 s (NFR-3 risk). L2 1, L3 1, L4 1, L5 1.
- **C:** one provider, private VPC, no stored credential; dearest per hour; no native budget stop. L2 1, L3 1, L4 1, L5 1.
- **D:** no wake problem, fixed price; 8-15 tok/s est. misses NFR-3/NFR-4. L4 1.

**Wake options for A (CR-1)**

| Wake | Extra parts | Credentials | Extra cost | While stopped, users see |
|---|---|---|---|---|
| W1 manual | none (service + engine in the pod) | operator console only | $0 | connection errors; pod URL changes when the pod is recreated; no stable IP for T1 |
| W2 schedule + idle + manual | RunPod has no native schedule, so an external scheduler is needed (one more part) | scheduler holds a RunPod key | $0 | W1 outside the window |
| W3 free wake front (Cloudflare Worker) | Worker in a third provider, JS code | RunPod key in the Worker | $0 (free tier, unverified) | "warming, retry after N s"; auth and queue still in the pod |
| **W4 split gateway** | free gateway VM | RunPod Restricted key on the gateway | $0 (Oracle Always Free, egress free both ways) | P0 waits in queue (up to 300 s) through warm-up; P1 gets `model_warming` + retry-after; stable URL with T1 |

- **W4 design** ([design.md 5.2](../design.md)): gateway creates the pod with a per-wake engine key, terminates it after 15 idle min or 8 h awake, reaps orphans at boot. Cold start about 1.5-4 min. Engine link: provider HTTPS proxy, always streamed (100 s proxy limit).
- **W4 flags:** two hosts, two providers (NFR-9/FR-31 need v3 wording); Oracle may reclaim an idle Always Free VM; A1 capacity can be scarce; the RunPod key cannot be limited to one pod (bounded by the credit).
- **CPU fallback while waking:** possible (Qwen3-4B, 6-9 tok/s) but not recommended: a second model is a PRD non-goal and a CPU TextAuditAI call takes as long as the cold start.

## M2 Impact
- Eases M2: an always-on gateway is where an agent runtime, memory store and tool runner can live while the GPU sleeps; Qwen3-30B-A3B-2507 is tool-call trained with 262k native context.
- Extension point: yes, an `EngineHost` interface (`wake`, `sleep`, `status`) next to `Engine`, with `runpod`, `static` and `mock` built in M1; `aws-ec2` or `gcp-gce` later by adding one class.

## Recommendation
A with W4: the only option meeting NFR-3/NFR-4 warm near $14 typical, with a provider-enforced prepaid cap and no extra component, and a stable HTTPS URL with FR-8 errors while the GPU sleeps. If the VM preference is firm, B (NFR-3 risk) or C (about $24). Approve the 18.6 GB weight download to the cloud volume (D7).

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S3 | security-engineer | Engine never reachable without auth; firewall 443 (80 for ACME); non-root; no Docker socket | Accepted, adapted | Gateway as before; engine now remote: per-wake `--api-key` over the provider's HTTPS proxy (design section 8) |
| S2 (part) | security-engineer | Host-level max-uptime power-off | Accepted | Gateway terminates the pod after 8 h awake; prepaid balance bounds a gateway failure |

## Disputed - for Human Decision
(none)

## Decision

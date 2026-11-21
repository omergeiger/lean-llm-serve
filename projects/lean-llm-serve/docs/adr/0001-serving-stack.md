# ADR-0001: Serving stack - hosting, engine, model and wake behavior

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Accepted | full | hosting, engine, model, idle/wake behavior (FR-27, CR-1) | 2026-11-20 | Gate 2 answers round 2: GQ-1 (option A), GQ-8 (W4, CR-1 closed), GQ-10 (no CPU fallback), GQ-12 (option A) |

## Context
- 3-5 tok/s CPU rejected. Budget up to $50/month, target about $20, money to compute only; VM preferred; lean footprint and portability stand (Gate 2 answers round 1).
- Human prefers W4: a free always-on gateway (API, auth, queue, meter) that wakes a separate GPU engine host on demand through the `Engine` interface, returning `model_warming` (FR-8) while it starts.
- Prices (checked 2026-11-20), tok/s sources, sizing, per-use-case times: [design.md sections 5, 6, 13](../design.md). "Typical" = 45 GPU-awake hours/month.

## PRD Requirements Served
FR-1, FR-3, FR-5, FR-6, FR-8, FR-21 (wake limits), FR-26, FR-27, FR-30, FR-31, NFR-3, NFR-4, NFR-6, NFR-7, NFR-9, A-4 (PRD v4)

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
- **W4 flags:** two hosts, two providers (as PRD v4 NFR-9/FR-31); Oracle may reclaim an idle Always Free VM; A1 capacity can be scarce; the RunPod key cannot be limited to one pod (bounded by the credit).
- **CPU fallback while waking:** not in M1 (GQ-10); the composite-`Engine` seam stays.
- Provider background (plain language, open items resolved): [human-briefs/providers.md](../human-briefs/providers.md).

## M2 Impact
- Eases M2: an always-on gateway is where an agent runtime, memory store and tool runner can live while the GPU sleeps; Qwen3-30B-A3B-2507 is tool-call trained with 262k native context.
- Extension point: yes, an `EngineHost` interface (`wake`, `sleep`, `status`) next to `Engine`, with `runpod`, `static` and `mock` built in M1; `aws-ec2` or `gcp-gce` later by adding one class.

## Recommendation
A with W4: the only option meeting NFR-3/NFR-4 warm near $14 typical, with a provider-enforced prepaid cap and no extra component, and a stable HTTPS URL with FR-8 errors while the GPU sleeps. If the VM preference is firm, B (NFR-3 risk) or C (about $24). The 18.6 GB weight download to the cloud volume is approved (D7, see Decision).

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S3 | security-engineer | Engine never reachable without auth; firewall 443 (80 for ACME); non-root; no Docker socket | Accepted, adapted | Gateway as before; engine now remote: per-wake `--api-key` over the provider's HTTPS proxy (design section 8) |
| S2 (part) | security-engineer | Host-level max-uptime power-off | Accepted | Gateway terminates the pod after 8 h awake; prepaid balance bounds a gateway failure |
| S11 | security-engineer | Wake correctness: single-flight, adopt/terminate after create errors, wake timeout | Accepted | Cheap and prevents duplicate or orphan billed pods (design 5.2) |
| S12 | security-engineer | P1 forced-wake abuse: wake and awake limits | Accepted | Approved as GQ-11 A (design 7.3) |
| S14 | security-engineer | Proxy and GPU host see plaintext; reword P1 promise | Accepted | Approved as GQ-12 A: "not stored by the service" plus onboarding disclosure |
| S16 | security-engineer | Gateway single point: reconcile, key-hash export, pod-side TTL, external uptime check | Accepted in part | Reconcile, `lls keys export` and rebuild runbook accepted; external uptime monitor rejected (third-party account, D3; credit bounds loss, RunPod low-balance email is the external detector) |
| S20 | security-engineer | Pin GGUF SHA-256 and image digest | Accepted | One config value; hash checked once after download (design 5.1) |

## Disputed - for Human Decision
(none)

## Decision

- **Chosen:** option A (GQ-1). W4 split hosting: Oracle Cloud Always Free A1 gateway, always on; RunPod **Secure Cloud** RTX A5000 24 GB pod created on wake and terminated when idle (never Community Cloud); Qwen3-30B-A3B-Instruct-2507 Q4_K_M on llama.cpp; GPU fallback order A5000, 3090, A40, L4 (design 5.2). The pod being a container, not a VM, is accepted.
- **D7:** the 18.6 GB weight download to the RunPod network volume is approved (never to the Mac or the repo).
- **Wake (GQ-8, CR-1 closed):** `IDLE_MINUTES=15`, cold-start limit 5 min (NFR-6), `HOST_MAX_UPTIME_H=8`, all configurable; while waking P0 waits in the queue (up to 300 s), P1 gets `model_warming` with retry-after.
- **No CPU fallback in M1 (GQ-10);** seam kept.
- **Engine link (GQ-12 A):** accepted with disclosure that RunPod's proxy and GPU host see prompts in plaintext while processing; end-to-end TLS to the pod is a ready follow-up, not M1.
- **Implementation note (cycle 20, no change of decision):** `RunPodHost` uses RunPod REST API v2 (v1 retired 2026-11-15); one `gpu.id` per create, so the GPU fallback order is tried client-side. Field names: [build-plan.md section 6](../build-plan.md).

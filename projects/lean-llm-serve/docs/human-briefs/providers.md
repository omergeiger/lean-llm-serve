# Provider brief: Oracle Cloud and RunPod

| Supports | Written | Facts checked | Maintainer |
|---|---|---|---|
| Gate 2, GQ-1 serving stack ([ADR-0001](../adr/0001-serving-stack.md), option A: W4 split hosting) | 2026-11-20, by the human's assistant | 2026-11-20 (see [design.md section 13](../design.md) for sources) | architect, per `## Answers` |

A plain-language overview of the two providers in the recommended design. Technical details (sizing, lifecycle, prices with sources) stay in [design.md](../design.md) sections 5, 6, 7 and 13. Items marked **unverified** come from memory or second-hand sources and must be checked before deployment.

## In one line each

- **Oracle Cloud** gives a free, always-on small VM for the gateway. It's a bit fiddly to get and to keep.
- **RunPod** gives a cheap GPU by the minute, under a prepaid hard cap. It's not a VM, and it comes from a smaller provider.

## Oracle Cloud Infrastructure (OCI): the gateway host

**Who:** the cloud of Oracle Corp., the database company. It's a full cloud in the same class as AWS, Google Cloud and Azure (VMs, networking, storage), aimed mostly at enterprises. Hobbyists know it for the most generous free tier of the big clouds.

**What we use:** one Always Free Ampere A1 (Arm) VM, 1 OCPU / 2 GB, for the gateway: API, keys, queue, spend meter and the IP certificate.

**Always Free allowance (verified 2026-11-20 on Oracle's docs):**
- **Arm VMs:** 2 OCPU / 12 GB in total across A1 VMs. It was 4 / 24 before the 2026 cut.
- **Also included:** two small AMD VMs, block storage, and about 10 TB of outbound traffic a month.
- **No time limit**, unlike Google Cloud's 90-day trial credit.

**Sign-up:**
- **Card:** a credit card is required for identity verification. A Free Tier account is not charged unless upgraded to pay-as-you-go (**unverified**, second-hand: check the wording at sign-up).
- **Home region:** chosen once and permanent. Free resources live there.

**Known pain points:**
- **Capacity:** "Out of host capacity" errors when creating free A1 VMs are common in popular regions. You may need to retry, or pick a less busy home region.
- **Idle reclaim:** Oracle reclaims Always Free VMs that look idle over 7 days (low CPU, network and memory). The design sizes the gateway so memory use stays above the threshold; check the instance metrics after the first week. If reclaim still happens, upgrade the account to pay-as-you-go (Always Free resources stay unbilled) with a $1 budget alert, or move the gateway.
- **Account closures:** there are occasional reports of free accounts closed with little warning (**unverified**, anecdotal). That's one reason the gateway is portable (one deploy-target folder).
- **The console:** complex and enterprise-oriented. The runbook covers the steps.

## RunPod: the GPU engine host

**Who:**
- A US-based GPU cloud founded around 2022, popular with AI developers and small startups.
- It's in the same niche as Lambda, Vast.ai and Paperspace.
- **Unverified:** whether it holds SOC 2 compliance.

**Products:**
- **Pods:** a Docker container with a GPU attached, created on demand. This is what we use.
- **Serverless:** GPU functions that scale to zero. Not used; the human prefers not to rely on serverless.
- **Network volumes:** persistent storage in one data center. It holds the 18.6 GB model so each wake doesn't re-download it (25 GB at $0.07/GB-month, about $1.75/month).

**Two tiers:**
- **Secure Cloud:** machines in professional data centers run by vetted partners. **The design uses only this tier.** An A5000 costs $0.27/h (checked 2026-11-20).
- **Community Cloud:** cheaper machines run by individual hosts. Not used, for privacy reasons.

**Billing:** per-second, from prepaid credit. Usage draws the balance down, and pods stop when it runs out. Auto-reload is optional and stays **off**, so the prepaid balance is the hard monthly cap (ADR-0004).

**How the gateway uses it** (API only; the human never logs into pods):
1. Create a pod with the model volume attached and a per-wake engine key.
2. Wait until it's healthy.
3. Send requests through RunPod's HTTPS proxy (`https://<pod-id>-<port>.proxy.runpod.net`).
4. Delete the pod after 15 idle minutes or 8 hours awake.

**Known pain points:**
- **GPU availability:** a GPU type can be sold out in a data center at times. The volume ties the pod to one data center, so the design falls back through A5000, 3090, A40 and L4.
- **The proxy:**
  - It terminates HTTPS, so RunPod can technically see prompts in plaintext (decision GQ-12).
  - It drops requests after about 100 seconds unless they're streamed; the design always streams.
- **Access keys:** a RunPod key can't be limited to one pod. The prepaid balance limits the damage if the key leaks.
- **Volume at a $0 balance:** **unverified, open.** Some providers delete volumes after a grace period. Losing it means re-downloading the model, not losing data.
- **Size:** a younger, smaller company than the big clouds. Less of a concern here, because the engine sits behind the `EngineHost` interface.

## If a provider goes wrong

| Problem | Move to | Effort |
|---|---|---|
| Oracle capacity, reclaim or account closure | Google Cloud e2-micro free gateway (billing account must be reopened) or any small VPS | One deploy-target folder |
| RunPod availability, policy or trust | AWS g4dn Spot (ADR-0001 option B) or Google Cloud L4 Spot (option C) | One `EngineHost` adapter class, plus config |

## Open items for the architect

1. Find out what RunPod does with network volumes when the balance stays at $0, and state it in the runbook.
2. Confirm the Oracle Free Tier "cannot be billed" wording, and the SOC 2 status of RunPod Secure Cloud.
3. Keep this brief current if the provider choice changes at Gate 2.

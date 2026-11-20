# Cycle 7 - architect - Gate 2 round 1 rework

Source: architect report (used recovered research from cycle 6 as leads; prices re-checked 2026-11-20).

- Rewrote ADR-0001 (split hosting W4: free Oracle gateway + on-demand RunPod A5000 pod, Qwen3-30B-A3B-Instruct-2507) and ADR-0004 (external prepaid-credit cap + in-service meter, A1 at cap). Rewrote design.md. Small edits to ADR-0002 (4 slots, P1 max 3), ADR-0003 (T1 on gateway, gateway-to-engine link), ADR-0005/6/7 (references). All stay Proposed.
- Options (typical 45 GPU h/month): A Oracle + RunPod A5000 $0.27/h, ~$13.90, 80-120 tok/s est.; B Oracle + AWS g4dn Spot, ~$12.75, 20-40 tok/s, NFR-3 at risk; C all-GCP L4 Spot, ~$24, 40-75 tok/s; D always-on CPU Contabo, ~$25, 8-15 tok/s. Cold start 1.5-4 min. $50 buys ~175 A5000 h.
- External cap ranking: fixed-price plan > prepaid credit with auto-pay off (RunPod, recommended, worst-case overshoot $0) > AWS budget action (daily lag, trigger at $13) > alerts. GCP needs extra parts.
- W1-W4 compared; W4 recommended ($0 extra). Weak points: two providers, Oracle idle reclaim, RunPod key cannot be scoped to one pod, proxy sees plaintext.
- T1 works on the Oracle gateway. Unverified: tok/s, RunPod API details and cold start, Oracle reclaim rule, AWS lag.
- PRD v3 changes listed (9 items); CR-2 closed by budget raise; CR-1 resolved by W4.

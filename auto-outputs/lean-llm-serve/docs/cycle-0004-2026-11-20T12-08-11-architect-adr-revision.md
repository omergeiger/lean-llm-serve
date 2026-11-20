# Architect: ADR revision for the $0/$10 budget

- Rewrote design.md and ADR-0001..0007 (all Proposed; 0006/0007 confirm).
- Hosting ranking (prices checked 2026-11-20): 1) Oracle Always Free A1 (2 cores/12 GB now, not 4/24), $0, ~3-5 tok/s est.; 2) Oracle A1 PAYG ~$7.30-9.57 (sources disagree); 3) GCP L4 Spot ~$10 for 25-30 h, stops when idle; 4) Hetzner CX33 ~EUR 8.99.
- Recommendation: Oracle free A1, llama.cpp, Qwen3-8B (5.03 GB download on host), always-on. CR-1 no longer applies. New CR-2: NFR-3/NFR-4 (30 tok/s) unreachable within budget; recommend restating as measured-at-deploy targets.
- Security S1-S9 accepted (S2, S3, S6 adapted), S10 rejected as out of scope. P0 warm-up timeout returns model_warming. Cap stop: in-flight finish, boot while capped powers off after 15 min.
- Unverified: Oracle PAYG rates, GCP Spot/disk/IP, free-account cannot be billed, fixed IP, CPU speeds (estimates).
- ADR-0003 is ~861 words, slightly over the length rule.

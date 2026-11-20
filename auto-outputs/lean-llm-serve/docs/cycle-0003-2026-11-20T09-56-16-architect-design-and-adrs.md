# Architect turn - design and ADRs (cycle 3)
Wrote docs/design.md and ADR-0001..0007, all Proposed.
- ADR-0001 serving stack: recommend A (AWS g6.xlarge L4, llama.cpp, Qwen3-30B-A3B Q4, stop when idle; ~$15/mo idle, ~$87 typical). Alternatives: RunPod, Hetzner GEX44 always-on (~$200), Modal. Needs approval of ~18.6 GB model download (over 2 GB).
- Proposed cap $150/mo, warn 70%, P1 cut at 85%, hard stop at 100%, N=30 min.
- ADR-0002 queue: recommend B (two-level FIFO, one slot reserved for P0, one running request per P1 key).
- ADR-0003 auth: recommend A (hashed keys in SQLite, CLI managed, service terminates HTTPS).
- ADR-0004 cost: recommend A with A1 (self-metering, hard stop).
- ADR-0005 stack: recommend A (Python, 4 runtime deps).
- ADR-0006, ADR-0007: confirm ADRs.
- PRD review comments R-A-1..R-A-5. Change request CR-1 on FR-27 (options a-d, recommend a).
- Prices are from memory, to be verified before Gate 2.

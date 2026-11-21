# Security-engineer: U3 browser client review (cycle 39)
- No blocking findings. DOM sinks clean (no innerHTML/eval/inline script), CSP unchanged, key in module memory only, retry loop fails closed per R-S-3, admin notice per R-S-1/R-S-2.
- Non-blocking: (1) #key-form lacks method="post"; (2) authHeaders sends "Bearer null" after forget(); (3) newChat() busy-flag race with aborted turn (needs per-turn token).
- threat-model.md section 18 added. Risks R40 (Medium), R41, R42 (Low) open.

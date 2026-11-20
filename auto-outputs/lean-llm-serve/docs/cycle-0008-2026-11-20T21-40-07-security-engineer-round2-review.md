# Security-engineer turn: changed-parts review (cycle 8)

- Verdict: design can go to Gate 2; no blocking comments.
- S22 SMTP hardening (verified STARTTLS, password file permissions, DEPLOYMENT_ID validation, per-attempt deadline). S23 one P1 key can exhaust the shared P1 awake allowance (accepted, inherent in GQ-11 A; mitigate by revoking key or lowering allowance). S24 enforce wake counts from the wakes table only, add tests. S25 document two interpretations (no second 100% email after a cap raise; covered stages get no own email). S26 reword 100% email to "termination in progress or confirmed". All non-blocking, to be handled as build-step notes.
- threat-model.md updated: asset A13, T35-T37, residual risks R15-R16, SMTP password rule, new tests; T27, T29, T31 aligned with S16/S17 rejections.
- S16 and S17 rejections stay closed (AP1).

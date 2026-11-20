# Security-engineer turn - threat model and ADR review (cycle 3)
Wrote docs/threat-model.md (21 threats). Review comments S1-S10 on ADRs.
Blocking for Gate 2: S1 pre-auth protection (body cap, per-IP failed-auth throttle, timeouts, no key logging); S2 host-level max-uptime power-off, meter host uptime, only authenticated requests reset idle timer; S3 engine on internal network only, firewall 443 (80 for ACME), non-root, no Docker socket.
Non-blocking: S4 ACME/TLS key handling and digest pinning; S5 per-app admin keys; S6 minimal /readyz; S7 retention fails closed, secure_delete; S8 input limits, no input echo in logs; S9 default max_tokens, n=1, settle quota on disconnect; S10 optional key expires_at.

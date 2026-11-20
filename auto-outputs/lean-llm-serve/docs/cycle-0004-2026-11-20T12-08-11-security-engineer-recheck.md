# Security-engineer: re-check round

- No blocking items for Gate 2. S1, S2, S3 resolved.
- Non-blocking: 429 cooldown for bad keys only, per-/64 IPv6 bucket; ~30 s body-read deadline and auth before body; TLS_MODE=off only on loopback; runbook must verify firewall; certbot IP-cert support unverified (T2 fallback).
- Threat model updated in place: new T22 (cap false assurance on $0 host), T23 (cert renewal/IP change), T24 (TLS handshake flood), R9. Rejected S10 not reopened.

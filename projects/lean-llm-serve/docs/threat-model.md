# lean-llm-serve - Threat Model

Status: initial draft, written against PRD v2 and the proposed design (ADR-0001 to 0007). Mitigations marked "design" are in the proposed ADRs; "required" means they must be added to the design or build before the item counts as mitigated. Update when a decision or the code changes. Scope: M1 (LLM serving only).

## 1. Assets

| ID | Asset | Why it matters |
|---|---|---|
| A1 | Admin (P0) API keys | Highest priority, no per-key quota by default; used by three apps, so a leak is spend and priority abuse |
| A2 | Invited (P1) API keys | Hand-issued to up to 10 (max 100) people; leak means free GPU use and quota burn |
| A3 | GPU host spend (awake hours, fixed costs) | A public, GPU-backed endpoint is worth abusing; a bill overrun is the main financial risk |
| A4 | P0 prompt and completion content (30 d) | May contain private documents from the owner's apps |
| A5 | P1 prompts and completions | Must never be stored; privacy promise to invited users |
| A6 | Request metadata (30 d) | Usage patterns; low sensitivity but personal-ish |
| A7 | TLS private key | Lets an attacker impersonate the endpoint and read bearer keys |
| A8 | Host and the SQLite file (key hashes, usage, content) | Full compromise of the above |
| A9 | Capacity for P0 (latency, availability) | Owner's apps depend on it; P1 and anonymous traffic must not degrade it |

## 2. Trust boundaries and entry points

1. Internet to service (HTTPS, only exposed port; the only unauthenticated paths are liveness and readiness).
2. Authenticated client to tier: the tier comes from the key only, never from the request.
3. Service to inference engine (HTTP, same host; the engine has no auth of its own, so it must be unreachable from outside the host).
4. Service to host (idle sentinel file, SQLite volume, certificate volume).
5. Operator (CLI on host, provider console) to everything: the operator is trusted; operator workstation security is out of scope.

Attacker types: anonymous internet scanner; invited user (P1) acting greedily or maliciously; holder of a leaked key (P0 or P1); a curious or compromised container on the host.

## 3. Threats and mitigations (STRIDE-lite)

| # | Threat | Type | Asset | Mitigation | Status |
|---|---|---|---|---|---|
| T1 | Key guessing or flooding with bad keys | S, D | A1, A2 | 256-bit random keys, so guessing is infeasible; SHA-256 lookup; per-IP failed-auth throttle and a pre-auth request body cap; failed attempts never log the presented key | design (keys); required (throttle, body cap) |
| T2 | Key leaked (logs, URL, repo, shell history, client config) | I | A1, A2 | Bearer header only, never URL (FR-9); key shown once by the CLI, generated not typed; hash only at rest; per-key revoke within 60 s; secret scan in the quality gate (NFR-13); separate admin key per app so one leak is one revoke | design; required (per-app admin keys in runbook) |
| T3 | Tier escalation (invited user claims P0) | E | A9 | Tier read from the key row only; no tier header or body field; unknown or missing tier value fails closed to the lowest tier; test that tier headers and `user` fields are ignored | design; test required |
| T4 | Invited user floods the service, starves P0 | D | A9 | P0 reserved slot, P1 max 3 of 4 slots, 1 in-flight per P1 key, depth and wait limits, requests/min and tokens/day, FR-7 token caps, default `max_tokens` applied when absent, `n > 1` rejected | design; required (default max_tokens, n) |
| T5 | Unauthenticated traffic or probes keep the host awake or burn CPU | D, cost | A3 | Only authenticated, admitted generation requests reset the idle timer; unauthenticated and rejected requests do not; engine is never reached before auth | required (spec in ADR-0001/0004) |
| T6 | Budget overrun: leaked or abused key, trickle traffic that prevents idle shutdown, wedged service that keeps the host on | cost | A3 | Staged awake-time meter with P1 cutoff 85% and hard stop 100% (ADR-0004); provider budget alert as backstop; host-level maximum-uptime power-off that does not depend on the service | design (meter); required (host-level ceiling) |
| T7 | Meter under-reports (wrong hourly rate, service down while host is up, boot time uncounted) | T, cost | A3 | Meter counts host uptime, not process uptime; rate set once in config and checked in the runbook against the provider price; on boot with the cap reached, the service refuses work and runs the idle action again | required |
| T8 | Engine exposed directly (no auth on llama-server) | S, E | A3, A5 | Engine on an internal container network only, no published port; host firewall allows only 443 inbound (80 only during the ACME one-shot); verified in the deploy runbook | required (design text) |
| T9 | Plaintext exposure of keys and content | I | A1, A2, A4, A5 | Service terminates TLS itself; no plaintext listener except the ACME challenge; certificate expiry fails closed; TLS key on a host volume with 0600 permissions, outside the repo | design; required (no-fallback, perms) |
| T10 | P1 content leaks to a log, error body log, exception trace, engine log, validation error echo | I | A5 | Content-free logging by construction (log metadata fields from an allow-list, never the request object); validation and exception handlers log code and field names only; engine run without verbose or prompt logging; container log size limits; SM-7 test that greps logs and store for a canary string, including error paths | design (policy); test required |
| T11 | Free-text metadata fields (`session_id`, `user`, model name) smuggle content into stored metadata | I | A5 | Strict length and charset limit (for example 64 chars of A-Z a-z 0-9 _ -); reject otherwise | required |
| T12 | Retention misconfiguration stores P1 content, or content outlives its period | I | A4, A5 | Missing or invalid `content_days` defaults to 0 (never store) and fails startup validation; one write-path policy function with a test; hourly sweeper; SQLite `secure_delete` on or periodic VACUUM so deleted P0 rows do not linger in free pages or WAL | design (sweeper); required (fail-closed default, secure delete) |
| T13 | Provider volume snapshots or backups keep P0 content past 30 d | I | A4 | Runbook: no automatic snapshots of the data volume, or document that they extend retention | open |
| T14 | Admin key abuse: reads all users' usage, no quota | E, I | A1 | `/admin/usage` is P0-only; content lookup is CLI-only on the host, never over HTTP; recommend a generous safety ceiling on admin requests/min | design; recommended |
| T15 | Slow-read or slow-send clients hold slots or sockets (slowloris, SSE stalls) | D | A9 | Total request timeout (120 s), uvicorn header and keep-alive timeouts, concurrency cap, client timeout can only lower the server limit | required (config values) |
| T16 | Quota bypass through restarts, disconnects or streaming | T | A3 | tokens/day persisted per request; reserve then settle, including on client disconnect and mid-stream cancel; requests/min is in memory (resets on restart, acceptable) | design; test required |
| T17 | Prompt injection making the model reveal other users' data | I | A4, A5 | M1 has no tools, no shared memory, no cross-request state; each request is stateless. Re-assess for M2 | accepted for M1 |
| T18 | Client IP spoofing through forwarded headers to evade per-IP limits | S | A9 | No reverse proxy, so the socket address is the client; forwarded headers are never trusted | design |
| T19 | Compromised service container powers off the host or reads other volumes | D, E | A3, A8 | Service gets only its data volume, the sentinel directory and the certificate volume (read-only); non-root user; no Docker socket mount | required (compose review) |
| T20 | Supply chain: certbot, engine and base images, Python dependencies | T | all | Pin image digests and dependency versions; four runtime dependencies kept (ADR-0005); no new dependency without an ADR line | required |
| T21 | Readiness endpoint leaks spend state to the public | I | A3 | Public readiness returns ready or not ready only; budget status goes to the P0 usage report | required (ADR-0004 text) |

## 4. Key handling rules

- Format: `lls_` plus 32 random bytes, generated with the standard-library secrets module. Stored only as SHA-256 plus an 8-character display prefix.
- Never in: code, tests (use generated throwaway keys), `.env.example`, docs, logs, error bodies, URLs. A rejected key is never echoed.
- The SQLite file and certificate files are mode 0600 and owned by the service user.
- Revocation is an update to the key row; the service cache is at most 30 s, so refusal lands within 60 s.
- Rotation: create the new key, switch the client, revoke the old one. Optional key expiry date is a cheap later addition.

## 5. Residual and open risks

| # | Risk | Severity | Note |
|---|---|---|---|
| R1 | Leaked P0 key can spend up to the budget cap before it is noticed | Medium | Bounded by the 85% and 100% stages and the host ceiling; per-app admin keys limit what must be rotated |
| R2 | Budget estimate drifts from the real bill (rate changes, forgotten boots) | Medium | Provider budget alert is the only independent check; it notifies and does not enforce |
| R3 | Service is directly exposed with no proxy or WAF; protocol-level attacks fall on uvicorn | Medium | Accepted for lean footprint; mitigated by the firewall, timeouts and body caps |
| R4 | In-memory rate windows and queue reset on restart | Low | Accepted; tokens/day is persisted |
| R5 | Provider snapshots and host disk are outside the retention sweeper | Low to Medium | T13; runbook item |
| R6 | One host, one key store: host compromise exposes all content and every stored hash | Medium | Hashes of 256-bit keys are not reversible; P1 content is not stored; P0 content is exposed |
| R7 | Model output may itself contain sensitive text echoed from a prompt (P0, stored 30 d) | Low | By design for debugging |
| R8 | M2 (tools, memory, web search, MCP) will need a new threat model pass | High for M2 | Out of scope now; reserved fields are refused by the feature gate |

## 6. Verification plan (build and harden)

- Unit tests: tier from key only; revoked key refused after cache expiry; 100 keys; failed-auth throttle; body cap; reserved fields refused.
- Retention test (SM-7): a canary string sent as P1 appears in no log line, store file, WAL or error response; P0 content and all metadata are gone after the period using a fake clock.
- Secret scan in the quality gate over code, tests, config and docs.
- Cost tests: stage transitions, cap at boot, unauthenticated requests do not reset the idle timer.
- Deploy review: published ports, firewall, TLS file permissions, volume mounts (infra review before release).

# lean-llm-serve - Threat Model

Status: draft, written against PRD v2 and the revised design (ADR-0001 to 0007; recommended host: Oracle Always Free A1, CPU-only, always-on, llama.cpp + Qwen3-8B, 2 slots, Let's Encrypt IP certificate). Mitigations marked "design" are in the proposed ADRs; "required" means they must be added to the design or build before the item counts as mitigated. Update when a decision or the code changes. Scope: M1 (LLM serving only).

## 1. Assets

| ID | Asset | Why it matters |
|---|---|---|
| A1 | Admin (P0) API keys | Highest priority, no per-key quota by default; used by three apps, so a leak is spend and priority abuse |
| A2 | Invited (P1) API keys | Hand-issued to up to 10 (max 100) people; leak means free GPU use and quota burn |
| A3 | Host spend (uptime, fixed costs) | Expected $0 on the free CPU host; a bill appears only if the host is moved to a billed shape or the account is upgraded. On a GPU option, a bill overrun is the main financial risk |
| A4 | P0 prompt and completion content (30 d) | May contain private documents from the owner's apps |
| A5 | P1 prompts and completions | Must never be stored; privacy promise to invited users |
| A6 | Request metadata (30 d) | Usage patterns; low sensitivity but personal-ish |
| A7 | TLS private key | Lets an attacker impersonate the endpoint and read bearer keys |
| A8 | Host and the SQLite file (key hashes, usage, content) | Full compromise of the above |
| A9 | Capacity for P0 (latency, availability) | Owner's apps depend on it; P1 and anonymous traffic must not degrade it. On 2 CPU cores at 3-5 tok/s, capacity is the scarce resource, not money |

## 2. Trust boundaries and entry points

1. Internet to service (HTTPS on 443; port 80 open at the firewall but listened on only by the seconds-long ACME renewal; the only unauthenticated paths are liveness and readiness).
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
| T4 | Invited user floods the service, starves P0 | D | A9 | P0 reserved slot, P1 max slots per profile (CPU: 1 of 2; GPU: 3 of 4), 1 in-flight per P1 key, depth and wait limits, requests/min and tokens/day, FR-7 token caps, default `max_tokens` applied when absent, `n > 1` rejected | design; required (default max_tokens, n) |
| T5 | Unauthenticated traffic or probes burn CPU (and, on a stop-on-idle GPU host, keep it awake) | D, cost | A3, A9 | Engine never reached before auth; on a stop-on-idle host only authenticated, admitted generation requests reset the idle timer | design |
| T6 | Spend overrun. On the free CPU host: host moved to a billed shape or account upgraded to Pay As You Go. On a paid or GPU host: leaked or abused key, trickle traffic, wedged service | cost | A3 | Free host: account kept Free Tier only plus a provider budget alert (runbook; both outside the service, second-hand, verify at sign-up). Paid or GPU host: staged meter with P1 cutoff 85% and cap 100% (ADR-0004), host-level maximum-uptime power-off in the stop-on-idle profile | design; runbook items required |
| T7 | Meter under-reports (wrong rate, service down while host is up, boot time uncounted) | T, cost | A3 | Meter counts host uptime, not process uptime; rates in config, checked in the runbook against the provider price; on boot with the cap reached, capped mode then power-off after 15 min. On the free host the meter is inert (rates 0) and is not a control; see T22 | design |
| T8 | Engine exposed directly (no auth on llama-server) | S, E | A3, A5 | `internal: true` compose network, no published port (a published port would bypass host iptables via Docker rules); cloud security list and host iptables allow 443 and 80 only; verified in the deploy runbook | required (design text, runbook check) |
| T9 | Plaintext exposure of keys and content | I | A1, A2, A4, A5 | Service terminates TLS itself; no plaintext listener except the ACME challenge; expired or missing cert fails closed; TLS key on a host volume with 0600 permissions, outside the repo; `TLS_MODE=off` must refuse to start unless bound to loopback (tests only) | design; required (no-fallback, perms, `off` guard) |
| T10 | P1 content leaks to a log, error body log, exception trace, engine log, validation error echo | I | A5 | Content-free logging by construction (log metadata fields from an allow-list, never the request object); validation and exception handlers log code and field names only; engine run without verbose or prompt logging; container log size limits; SM-7 test that greps logs and store for a canary string, including error paths | design (policy); test required |
| T11 | Free-text metadata fields (`session_id`, `user`, model name) smuggle content into stored metadata | I | A5 | Strict length and charset limit (for example 64 chars of A-Z a-z 0-9 _ -); reject otherwise | required |
| T12 | Retention misconfiguration stores P1 content, or content outlives its period | I | A4, A5 | Missing or invalid `content_days` defaults to 0 (never store) and fails startup validation; one write-path policy function with a test; hourly sweeper; SQLite `secure_delete` on or periodic VACUUM so deleted P0 rows do not linger in free pages or WAL | design (sweeper); required (fail-closed default, secure delete) |
| T13 | Provider volume snapshots or backups keep P0 content past 30 d | I | A4 | Runbook: no automatic snapshots of the data volume, or document that they extend retention | open |
| T14 | Admin key abuse: reads all users' usage, no quota | E, I | A1 | `/admin/usage` is P0-only; content lookup is CLI-only on the host, never over HTTP; recommend a generous safety ceiling on admin requests/min | design; recommended |
| T15 | Slow-read or slow-send clients hold slots or sockets (slowloris, SSE stalls) | D | A9 | Total request timeout (per profile: 600 s CPU, 120 s GPU) applies to generation only, so a separate short body-read deadline (about 30 s) is also required; auth headers checked before the body is read;  uvicorn header and keep-alive timeouts, concurrency cap, client timeout can only lower the server limit | required (config values) |
| T16 | Quota bypass through restarts, disconnects or streaming | T | A3 | tokens/day persisted per request; reserve then settle, including on client disconnect and mid-stream cancel; requests/min is in memory (resets on restart, acceptable) | design; test required |
| T17 | Prompt injection making the model reveal other users' data | I | A4, A5 | M1 has no tools, no shared memory, no cross-request state; each request is stateless. Re-assess for M2 | accepted for M1 |
| T18 | Client IP spoofing through forwarded headers to evade per-IP limits | S | A9 | No reverse proxy, so the socket address is the client; forwarded headers are never trusted | design |
| T19 | Compromised service container powers off the host or reads other volumes | D, E | A3, A8 | Service gets only its data volume, the sentinel directory and the certificate volume (read-only); non-root user; no Docker socket mount | required (compose review) |
| T20 | Supply chain: certbot, engine and base images, Python dependencies | T | all | Pin image digests and dependency versions; four runtime dependencies kept (ADR-0005); no new dependency without an ADR line | required |
| T21 | Readiness endpoint leaks spend state to the public | I | A3 | Public readiness returns `ready`/`not_ready` plus one `budget_warn` boolean (FR-22); figures only in the P0 usage report | design |
| T22 | Cost cap gives false assurance on the $0 host (rates 0, so it can never trip) | T, cost | A3 | Documented as inert on option A; real guards are Free Tier-only account and budget alert (T6). Per-key tokens/day and P1 slot limits protect capacity, not money | accepted; runbook |
| T23 | TLS availability: 160-hour IP certificate not renewed (timer or port 80 broken), or the public IP changes | D | A9 | Fail closed after expiry (no plaintext); renewal attempted every 12 h and at boot; reserved public IP; runbook check of cert expiry; T2 self-signed pinned is the fallback. Verify the pinned certbot version supports IP certificates before relying on T1 | required (runbook, certbot check) |
| T24 | Pre-auth CPU exhaustion on 2 cores: TLS handshake floods and connection churn arrive before the failed-auth throttle and the body cap apply | D | A9 | `limit_concurrency`, keep-alive and header timeouts, cloud security list; failed-auth throttle should cover bad keys only so a shared NAT address cannot lock out valid keys; per /64 for IPv6 | design; residual (R3) |

## 4. Key handling rules

- Format: `lls_` plus 32 random bytes, generated with the standard-library secrets module. Stored only as SHA-256 plus an 8-character display prefix.
- Never in: code, tests (use generated throwaway keys), `.env.example`, docs, logs, error bodies, URLs. A rejected key is never echoed.
- The SQLite file and certificate files are mode 0600 and owned by the service user.
- Revocation is an update to the key row; the service cache is at most 30 s, so refusal lands within 60 s.
- Rotation: create the new key, switch the client, revoke the old one. Optional key expiry date is a cheap later addition.

## 5. Residual and open risks

| # | Risk | Severity | Note |
|---|---|---|---|
| R1 | Leaked P0 key can burn capacity (and, on a paid host, spend up to the cap) before it is noticed | Medium on CPU host (capacity), Medium on paid host | Per-app admin keys limit rotation; recommend an admin requests/min ceiling (T14) |
| R2 | Budget estimate drifts from the real bill, or is inert at $0 | Medium | Provider budget alert and Free Tier-only account are the real checks; the alert notifies and does not enforce; Oracle terms and the 2026 halving are second-hand |
| R3 | Service is directly exposed with no proxy or WAF; protocol and TLS-handshake attacks fall on uvicorn and 2 cores | Medium | Accepted for lean footprint; mitigated by the firewall, timeouts and body caps (T24) |
| R9 | 160-hour certificate renewal failure takes the service offline within days | Low to Medium | T23; runbook expiry check |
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

# ADR-0006: OpenAI-compatible chat-completions, with streaming

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Accepted | confirm | API shape, streaming | 2026-11-20 | Answers OQ-6 (A), OQ-7 (A if cheap); GQ-6 confirmed (Gate 2 answers round 1, unchanged in round 2) |

**Context:** OQ-6 fixes the OpenAI-compatible chat-completions shape; OQ-7 includes streaming only if cheap. llama-server (ADR-0001) streams SSE natively; the service passes chunks through and reads the final usage. The gateway always streams from the remote engine, even for non-streaming clients, to stay under the provider proxy's 100 s limit (ADR-0001 A).
**Serves:** FR-1 to FR-8, FR-33, NFR-4 (PRD v4). **Use cases:** DebatingAgents helps (speaker turns start under 1 s warm); TextAuditAI and EnglishUnseenTutorAgent neutral.

| Option | Footprint | Monthly cost | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| `/v1/chat/completions` + `/v1/models`, `stream: true` in M1 | code only | $0 / $0 | none | low | 12 |

- `stream: true` with `response_format: json_schema` is rejected with `unsupported_feature` (FR-3). Defaults: `max_tokens` = tier cap when absent, `n > 1` rejected (S9).

**M2 Impact:** tool fields are refused by one feature gate (FR-33); M2 flips it. **Recommendation:** confirm, with streaming in M1.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S9 (part) | security-engineer | Default `max_tokens`, `n = 1` | Accepted | Bounds per-request cost on a slow host |

## Decision
Confirmed (GQ-6): OpenAI-compatible `/v1/chat/completions` and `/v1/models`, streaming in M1.

- **Amendment note (M1.5, accepted at M1.5 Gate 2 GQ-M4 (a), 2026-11-21):** `GET /v1/models` also returns the `x-lls-tier` response header for the calling key (PRD v5 FR-46, FR-52). Additive only: body, status codes and every other behavior unchanged. Design: design.md 15.2.

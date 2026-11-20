# ADR-0006: OpenAI-compatible chat-completions, with streaming

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | confirm | API shape, streaming | 2026-11-20 | Answers OQ-6 (A), OQ-7 (A if cheap) |

**Context:** OQ-6 fixes the OpenAI-compatible chat-completions shape; OQ-7 includes streaming only if the engine gives it cheaply. llama-server (ADR-0001) streams SSE natively, so the service only passes chunks through and reads the final usage.
**Serves:** FR-1 to FR-8, FR-33, NFR-4 (PRD v2). **Use cases:** DebatingAgents helps (streamed turns); TextAuditAI and EnglishUnseenTutorAgent neutral (no streaming).

| Option | Footprint | Monthly cost | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| `/v1/chat/completions` + `/v1/models`, `stream: true` in M1 | code only, no new dependency | $0 / $0 | none | low | 12 |

- `stream: true` with `response_format: json_schema` is rejected with `unsupported_feature` (invalid JSON cannot be withdrawn once sent, FR-3).
- If the human picks an engine without cheap streaming, `stream: true` is rejected instead (FR-5 fallback).

**M2 Impact:** tool fields are recognized and refused by one feature gate (FR-33); M2 flips it. **Recommendation:** confirm, with streaming in M1.

## Decision

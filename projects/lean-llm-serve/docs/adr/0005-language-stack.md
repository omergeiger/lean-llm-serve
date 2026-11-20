# ADR-0005: Language, stack and runtime dependencies

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Proposed | full | language/stack, runtime dependency list | 2026-11-20 | pending |

## Context
- The service is an async gateway: auth, queue, SQLite, HTTP streaming to the engine. Every runtime dependency needs a one-line reason (D3).
- Must run and test on a GPU-less Mac in a project-local environment (FR-29, NFR-12; no system-wide installs).
- M2 needs an agent runtime, tool calls and MCP clients in the same process (PRD section 11).

## PRD Requirements Served
FR-1, FR-3, FR-5, FR-28, FR-29, NFR-1, NFR-5, NFR-9, NFR-12 (PRD v2)

## Reference Use Cases Affected
- EnglishUnseenTutorAgent: helps - same language; its framework already has an OpenAI-compatible client path.
- DebatingAgents / TextAuditAI: neutral - they call over HTTP.

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: Python 3.12, Starlette + uvicorn + httpx + jsonschema | image about 160 MB | $0 / $0 | low | low | 11 |
| B: Go, stdlib `net/http` + pure-Go SQLite + a JSON Schema lib | image about 25 MB | $0 / $0 | low | low | 12 |
| C: TypeScript on Node 22, Fastify + better-sqlite3 + ajv | image about 200 MB | $0 / $0 | low | low | 10 |

- **A:** 4 runtime dependencies (below); stdlib `asyncio`, `sqlite3`, `tomllib`, `secrets`. L3 1 (Python base image), but the engine image (about 2-3 GB) and weights dominate anyway.
- **B:** smallest artifact and a single binary. The agent, MCP and evaluation ecosystem M2 will lean on is thinner, and contributors are slower to iterate.
- **C:** matches two reference apps' language. More transitive dependencies; native SQLite addon needs a build toolchain. L1 1, L3 1.
- FastAPI was considered as a variant of A: it adds pydantic and OpenAPI generation for one convenience. Rejected.

**Runtime dependencies (option A):**
- `starlette` - ASGI routing and server-sent-event responses without writing a framework.
- `uvicorn` - ASGI server with built-in TLS (ADR-0003).
- `httpx` - async HTTP client with streaming and cancellation for the engine adapter; its `MockTransport` tests the adapter with no second process.
- `jsonschema` - validates structured output against the caller's schema (FR-3); no stdlib equivalent.

Dev-only: `pytest` (tests use anyio's pytest plugin, already pulled in by Starlette).

## M2 Impact
- Eases M2: the MCP Python SDK and most agent tooling are Python-first, and the in-process scheduler (ADR-0002) can be called directly by an agent runtime. Extension point: no extra one needed.

## Recommendation
Option A. B is one point leaner on image size, but A keeps the M2 path short (MCP and agent libraries) with only four small dependencies, and the image-size difference is negligible next to the engine image and model weights.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|

## Disputed - for Human Decision
(none)

## Decision

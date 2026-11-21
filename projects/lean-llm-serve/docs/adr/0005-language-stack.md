# ADR-0005: Language, stack and runtime dependencies

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Accepted | full | language/stack, runtime dependency list | 2026-11-20 | Gate 2 answers round 1 GQ-5; unchanged in round 2 |

## Context
- The service is an async gateway: auth, queue, SQLite, HTTP streaming to the engine. Every runtime dependency needs a one-line reason (D3).
- Must run and test on a GPU-less Mac in a project-local environment (FR-29, NFR-12) and run on an arm64 host (ADR-0001 A).
- M2 needs an agent runtime, tool calls and MCP clients in the same process.

## PRD Requirements Served
FR-1, FR-3, FR-5, FR-28, FR-29, FR-34, NFR-1, NFR-5, NFR-9, NFR-12 (PRD v4)

## Reference Use Cases Affected
- EnglishUnseenTutorAgent: helps - same language; its framework has an OpenAI-compatible client path.
- DebatingAgents / TextAuditAI: neutral - they call over HTTP.

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: Python 3.12, Starlette + uvicorn + httpx + jsonschema | image about 160 MB, multi-arch | $0 / $0 | low | low | 11 |
| B: Go, stdlib `net/http` + pure-Go SQLite + JSON Schema lib | image about 25 MB | $0 / $0 | low | low | 12 |
| C: TypeScript on Node 22, Fastify + better-sqlite3 + ajv | image about 200 MB | $0 / $0 | med: native addon on arm64 | low | 10 |

- **A:** 4 runtime dependencies; stdlib `asyncio`, `sqlite3`, `tomllib`, `secrets`, `ssl`. L3 1 (Python base image). Memory use (about 60-100 MB) fits a 1 OCPU / 2 GB gateway VM.
- **B:** smallest artifact; thinner M2 agent and MCP ecosystem, slower iteration. **C:** more transitive dependencies; native SQLite addon needs a toolchain. L1 1, L3 1. FastAPI (variant of A) rejected: adds pydantic for one convenience.

**Runtime dependencies (option A):**
- `starlette` - ASGI routing and server-sent-event responses without writing a framework.
- `uvicorn` - ASGI server with built-in TLS (ADR-0003), so no proxy process.
- `httpx` - async streaming client with cancellation for the engine adapter; `MockTransport` tests it with no second process.
- `jsonschema` - validates structured output against the caller's schema (FR-3); no stdlib equivalent.

**Deploy-only images (not service dependencies):** `llama.cpp` server CUDA image - the engine on the GPU host (ADR-0001 A/B/C; CPU build for D); `certbot` one-shot image - issues and renews the IP certificate on the gateway, exits after each run (ADR-0003). Both pinned by digest. Dev-only: `pytest`.

**Gateway/engine split (ADR-0001 W4) adds no dependency:** the RunPod REST calls use `httpx`; option B's AWS request signing (SigV4) would be about 60 lines of stdlib `hmac`/`hashlib`, not `boto3`. The gateway image stays arm64-capable for the Oracle A1 host.

**Budget email alerts (FR-34) add no dependency:** stdlib `smtplib`, `email.message` and `ssl` over SMTP submission (587 STARTTLS or 465), run in a worker thread (design 7.2).

## M2 Impact
- Eases M2: the MCP Python SDK and most agent tooling are Python-first, and the in-process scheduler can be called directly by an agent runtime. Extension point: none extra.

## Recommendation
Option A. B is one point leaner on image size, but A keeps the M2 path short with four small dependencies, and builds unchanged for the arm64 host.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| S4 (part) | security-engineer | Pin image digests and dependency versions | Accepted | Pinned images and a locked dependency file; no new dependency without an ADR line |

## Disputed - for Human Decision
(none)

## Decision
- **Chosen:** option A. Python 3.12 with starlette, uvicorn, httpx and jsonschema as the only runtime dependencies (GQ-5). Email alerts use the standard library only.

- **Amendment note (M1.5, accepted at M1.5 Gate 2 GQ-M4 (a), 2026-11-21):** the web chat UI adds no runtime dependency (ADR-0008, ADR-0009). Its files are plain HTML/CSS/ES modules inside the package. Dev-only: Node's built-in test runner (Node already on the Mac, no packages), launched from pytest; never in the image.

- Implementation note (H1, AD-58): ruff is the dev-only linter and formatter (AD-12); the quality gate checks `ruff check .` and `ruff format --check .`.

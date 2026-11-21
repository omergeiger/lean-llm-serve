# ADR-0008: Web chat UI delivery - served by the gateway under `/chat`

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Accepted | full | UI serving (path, mechanism, response headers, caching, on/off switch) | 2026-11-21 | Answers, M1.5 Gate 2 (2026-11-21): GQ-M1 (a); AD-66 to AD-70 confirmed |

## Context
- OQ-15 (a) is settled: the existing gateway serves the UI from its own origin under one fixed path, not a catch-all at `/` (FR-35, FR-52). What remains: the path, how the files are served, and the exact headers (NFR-20).
- Static files load without a key (FR-35 exception to FR-9); M1 API responses must not change except `x-lls-tier` on `GET /v1/models` (FR-52, see ADR-0006 note).
- No new host, process, store or external service (NFR-14, NFR-9).

## PRD Requirements Served
FR-35, FR-37, FR-45, FR-52, NFR-14, NFR-15, NFR-16, NFR-20, SM-9 (PRD v5)

## Reference Use Cases Affected
- DebatingAgents / TextAuditAI / EnglishUnseenTutorAgent: neutral - no API change; `/chat` is a new path no app calls.

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: In-memory allow-list routes in the gateway (`ui.py`, about 60 lines) | 0 new parts; under 100 KB in the image | $0 / $0 | none | low | 12 |
| B: Starlette `StaticFiles` mount at `/chat` plus a header middleware | 0 new parts | $0 / $0 | none | low | 12 |
| C: Reverse proxy container (Caddy or nginx) serving the files in front of the gateway | +1 long-running process | $0 / $0 | med: second config, TLS moves | low | 7 |

- **A:** at startup, read the fixed file list (`index.html`, `app.css`, the `.mjs` modules, `icon.svg`) from the package into memory with a fixed content type and a SHA-256 ETag. One route per file; nothing else under `/chat` resolves. No path handling at request time, so no traversal, symlink or stray-file exposure. Headers set in the same handler, so API responses cannot pick them up.
- **B:** same cost and score, but serves whatever is in the directory, resolves paths per request, and needs a middleware scoped to `/chat` to add headers (an error in scoping would leak headers onto M1 API responses or miss UI responses). Kept as the fallback.
- **C:** breaks NFR-9 (one long-running process per host) and moves TLS; L2 0, L3 1, L5 1. A separate static origin (object storage or a CDN page) was ruled out by OQ-15 (a) and FR-45.

**Details for A (design.md 15.2):** path `/chat` (page) and `/chat/<file>` (assets, root-relative URLs only); GET and HEAD only; `/`, `/chat/<unknown>` and everything else keep the M1 JSON 404. `UI_ENABLED` (default `1`, in `.env.example`) removes the routes when `0`. At startup the configured P0 content days (integer) replace the one `data-p0-days` placeholder in `index.html` before the ETag is computed (R-S-2; no new header or route). Headers on UI responses only: the CSP from design.md 15.2 (own origin only, no inline script, no `eval`, no plugins, no framing, Trusted Types enforced), `Permissions-Policy`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, `Cache-Control: no-cache` with ETag/304. No cookies, no CORS, no HTTP redirect (FR-35).

**New runtime dependency (D3):** none. Starlette (ADR-0005) already routes; files ship inside the existing package and image.

## M2 Impact
- Neither A nor B blocks M2: no server state, and `/` stays free for any later route. M2 history uses API routes and `session_id`, not the static path.
- Extension point worth leaving: no (a new file is one line in the allow-list).

## Recommendation
Option A. It ties with B on the rubric but has the smaller security review surface: a fixed file set held in memory, with headers set where the response is built. About 60 lines plus tests, and no new part.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| R-S-2 | security-engineer | Retention days from config, substituted into `index.html` at startup, ETag after | Accepted (Gate 2 condition) | Notice cannot go stale; integer only, no M1 API change |
| R-S-4 | security-engineer | Add `Permissions-Policy`, `object-src 'none'`; pin exact CSP in test; headers on HEAD and 304; ask about global `nosniff` | Accepted, except global `nosniff` | Cheap and explicit; M1 API stays unchanged (FR-52), JSON and SSE are not script gadgets |
| R-S-10 | security-engineer | Same `limit_concurrency` and timeouts; HEAD/304 never touch auth or quota; encoded traversal and `;x` tests | Accepted | Same app and server; handler calls no auth; two test rows |
| R-S-11 | security-engineer | Clickjacking covered; keep the no `Set-Cookie` test | Accepted (no change) | Already in the design |

## Disputed - for Human Decision
(none)

## Decision
- **Chosen:** option A (GQ-M1 a), with `UI_ENABLED` default `1` (AD-70 confirmed). Condition applied: R-S-2 (configured P0 days served in `index.html`). R-S-4, R-S-10, R-S-11 built in U1.

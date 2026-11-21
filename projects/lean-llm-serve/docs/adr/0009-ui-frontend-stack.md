# ADR-0009: Web chat UI front-end stack, markdown rendering, testing and Hebrew text

| Status | Kind | Areas covered | Date | Human decision ref |
|---|---|---|---|---|
| Accepted | full | front-end language/stack, markdown renderer, UI test tooling, FR-53 (Hebrew/RTL) | 2026-11-21 | Answers, M1.5 Gate 2 (2026-11-21): GQ-M2 (a), GQ-M3 (a), condition R-S-1 to R-S-3 |

## Context
- M1.5 definition and NFR-14: prefer no new runtime dependency; any build toolchain or framework needs a D3 reason. NFR-15 caps first load at 100 KB.
- FR-44 (OQ-13 b): safe markdown subset, raw HTML shown as text, no highlighting. NFR-20: no inline script, no `eval`.
- FR-50: logic tested with a JS runtime already on the Mac (Node 25 is at `/opt/homebrew/bin/node`), built-in runner, no packages, run from pytest; browser-only checks on a manual checklist; Playwright only with D10 approval.
- FR-53 (Should): Hebrew and mixed text only if low effort and low risk.

## PRD Requirements Served
FR-36 to FR-50, FR-53, NFR-14, NFR-15, NFR-17, NFR-18, NFR-19, NFR-20, SM-9, SM-10 (PRD v5)

## Reference Use Cases Affected
- DebatingAgents / TextAuditAI / EnglishUnseenTutorAgent: neutral - browser client only; no API or server change.

## Options
| Option | Footprint | Monthly cost (idle / typical) | Ops burden | Lock-in | Leanness /12 |
|---|---|---|---|---|---|
| A: Vanilla HTML/CSS + ES modules, in-house markdown subset (text to tree to DOM), no build | about 30-50 KB, 0 deps | $0 / $0 | none | low | 12 |
| B: A plus vendored `marked` + `DOMPurify` files (no build) | about 75-95 KB, 2 vendored libs | $0 / $0 | med: track library security releases | low | 9 |
| C: Vendored Preact + `htm` (no build) plus the in-house markdown | about 40-60 KB, 1 vendored lib | $0 / $0 | low | med | 11 |
| D: React or Svelte with a Vite build (npm, `node_modules`, lockfile) | build output 60-150 KB plus toolchain | $0 / $0 | high: toolchain, build step, audits | med | 7 |

- **A:** about 8 small modules (design.md 15.3). The renderer never makes HTML strings: it parses to plain objects and builds nodes with `createElement`/`textContent`, so model output cannot become markup by construction (the primary barrier; Trusted Types is a backstop only where supported). Links only `http:`/`https:`, shown with their host. Linear scanner, no backtracking regex.
- **B:** produces HTML strings, so it needs `innerHTML` plus a sanitizer, which is what FR-44 and Trusted Types are meant to avoid; full CommonMark features must be switched off. L1 1, L3 1, L6 1.
- **C:** declarative rendering for about 6 controls is not worth a vendored library; L1 1. **D:** a framework and toolchain for one page; L1 0, L3 1, L5 1; fails the M1.5 lean rule without a reason to give.

**Testing (all options; A shown):** pure modules (SSE parser, error mapping, retry rule, trim, markdown, conversation list) tested with `node --test` and no packages, launched by one pytest test so the existing gate runs them (the test fails, not skips, if `node` is missing). Python tests cover headers, size, external-URL and forbidden-API scans, Stop against a real local uvicorn process, and the data-store check. DOM, keyboard, NFR-18 browsers and NFR-19 go on the manual checklist, a human runbook step at first deploy. Playwright rejected: about 100-300 MB of browser binaries per engine, needs D10 approval, and the checklist covers the gap.

**FR-53 Hebrew/RTL: include.** `dir="auto"` on every rendered block (paragraph, list item) and on the input box; code blocks forced `dir="ltr"`; inline code `unicode-bidi: isolate`; CSS logical properties so list bullets follow the direction. About 10 lines, no dependency, supported by every NFR-18 browser. Residual risk: a mixed paragraph takes its direction from its first strong character (acceptable; the manual checklist has a Hebrew/English sample).

**New runtime dependency (D3):** none. Dev-only tool: Node (already on the Mac), built-in test runner only, never shipped in the image.

## M2 Impact
- Eases M2: the conversation is a plain ordered list of `{role, content, state}` objects that maps 1:1 to `messages`, so a `session_id`, server history and tool-call display can be added later; the renderer switches on block type, so a tool-call block is one more case. Nothing is built now.
- Extension point worth leaving: no beyond the plain list (no session id is sent, E-1 stays).

## Recommendation
Option A, with FR-53 included. It needs no dependency, no build and no toolchain, fits NFR-15 with margin, and makes FR-44 hold by construction instead of by sanitizer. FR-50 is met with tools already on the Mac.

## Review Log
| ID | Reviewer | Comment (short) | Decision | Reason |
|---|---|---|---|---|
| R-S-1 | security-engineer | P0 notice must say messages and answers are stored | Accepted (Gate 2 condition) | The stored P0 row holds the whole message list |
| R-S-2 | security-engineer | Notice uses configured P0 days from the server, not fixed 30 | Accepted (Gate 2 condition) | Read from `data-p0-days` (ADR-0008); fallback wording if absent |
| R-S-3 | security-engineer | Fresh `/readyz` before each auto-retry; only exact `waking`/`ready`; fail closed; about 5 retries | Accepted (Gate 2 condition) | Closes the stale-poll wake path (T49) at no cost |
| R-S-5 | security-engineer | Links: `href` from parsed URL, visible host, userinfo as text, strip bidi controls | Accepted | A few lines; blunts prompt-injected phishing (T48) |
| R-S-6 | security-engineer | Wider forbidden-API scan, `icon.svg` scan, Trusted Types named a backstop | Accepted | Test-only cost |
| R-S-7 | security-engineer | Fetch options; no raw errors shown; key field attributes; Forget drops the reference only | Accepted, except `autocomplete="off"` | OQ-11 (a) allows password-manager fill; keep `current-password` |
| R-S-8 | security-engineer | Show `location.origin` by the key field; onboarding: bookmark it | Accepted | One line plus a docs sentence (T47) |
| R-S-9 | security-engineer | Throttle re-render to about 100 ms; cap nodes and depth; 1 MB and deep-list tests | Accepted | Bounds the quadratic re-parse cheaply |
| R-S-12 | security-engineer | Strip bidi controls in inline code too | Accepted | Same helper as R-S-5 |
| R-S-13 | security-engineer | Onboarding names extensions and password managers; clear key on `pagehide` | Accepted | Two docs lines and one listener |

## Disputed - for Human Decision
(none)

## Decision
- **Chosen:** option A with FR-53 included (GQ-M2 a, GQ-M3 a). The CSP (no inline script, no `eval`, Trusted Types) must not be weakened. Conditions R-S-1 to R-S-3 applied in design.md 15.4; accepted R-S items are built in U1 to U6 (build-plan.md section 11).

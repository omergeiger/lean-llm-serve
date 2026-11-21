# lean-llm-serve - Product Requirements

| Version | Status | Date |
|---|---|---|
| v5 | Approved v5 | 2026-11-21 |

## 1. Objective

The owner runs several personal LLM applications that all call a closed, hosted model API today. They want a small service, under their own control, that serves one open-weight LLM over HTTP from a small always-on gateway and a GPU engine host woken on demand. The owner (admin) is the main user. Up to 10 invited people can also get access, and a two-tier priority queue makes sure admin requests always run first. The outcome for M1 is a service with few moving parts and a predictable bill. It authenticates every caller, speaks the OpenAI-compatible chat-completions API, orders requests by tier, enforces usage and cost limits, and returns reliable structured (JSON) output. That is enough for the three reference applications to run on it unchanged in shape. M2+ builds agentic application support on top of the same service. M1 must leave room for M2 without building any of it. **M1.5** (added in v5) gives people a lean, ChatGPT-like web chat page that talks to the same gateway through the same API, with streaming. Admin and invited users can then chat with the model from a browser, with nothing to install and no new host, service or stored data.

## 2. Target Users and Personas

| Persona | Who | What they need |
|---|---|---|
| **Admin (owner)** | The person who funds and runs the service and builds the reference apps. All reference apps use admin keys. | Their requests always run first. Structured JSON output they can rely on. A hard cap on spend. A simple way to add, change and revoke invited users. Visibility into usage and cost. Prompt and completion content kept 30 days for debugging. |
| **Admin as operator** | The same person doing operations. | Deploy and tear down from one runbook. Set the model, limits, retention and keys through configuration, with no code changes. A health and readiness view. Idle cost kept low (idle shutdown). |
| **Invited user** | Up to 10 people the admin knows personally, each with a hand-issued key. Can grow to 50, or 100 at most, through configuration only. | A documented OpenAI-compatible API with an API key. Served when there is spare capacity. Clear errors when they are rate-limited, over quota or the queue is busy, with a hint about when to retry. Fair treatment among invited users. Their prompts and completions are not stored by the service, and they are told up front that prompts are processed by a third-party GPU provider. |
| **App developer** | The admin, wiring a reference app to the service. | An API shape stock client libraries already speak, so moving an app to the service is mostly a change of base URL, key and model name. |
| **Chat user (M1.5)** | The admin or an invited user, chatting from a browser with their existing key. | A familiar chat page they open by URL, with nothing to install. Answers that stream in. A Stop button. Plain-language errors and model-warming status. A clear statement of what is kept and what is not. |

A future open-link user persona (anyone with a shared link) is out of scope for M1. See section 11.

## 3. Reference Use Cases

All three apps call a closed hosted model today. This section describes their workloads so M1 can serve them. **No changes to those repositories are planned here.** Moving an app to this service is the owner's separate decision and separate work. All three would use admin (P0) keys.

### 3.1 DebatingAgents

- **What it is:** a local single-page app that simulates a moderated debate between 2-5 user-defined personas. The user moves the debate forward one turn per button press and can edit a turn before committing it.
- **Request pattern:** short multi-turn. Each "next turn" makes 1-2 sequential calls: an optional moderator decision (short, about 256 output tokens max, JSON with the next speaker and a framing note), then the speaker's turn (system prompt is the persona, one user message holds the whole transcript, up to about 1,500 output tokens). The prompt grows with the transcript. An optional persona builder makes a web-search research call, then a structured-output synthesis call.
- **Latency tolerance:** low. A person waits on every turn and the button is disabled until it finishes. Seconds matter. A moderator decision should feel near-instant, and a speaker turn should start appearing or finish within tens of seconds.
- **Output format needs:** plain text for turns. JSON matching a schema for moderator decisions and persona synthesis. It sends no sampling parameters (no temperature or top-p).
- **Expected volume:** one user, short sessions. Roughly 10-40 calls per session and a few sessions per week. Bursty: one request at a time, back to back.
- **Priority tier:** P0 (admin key).
- **Needs on an open-weight backend:** a chat-completions endpoint with system and user messages and a max-tokens limit. Schema-constrained JSON output. Prompts of several thousand tokens (the transcript grows each turn). The web-search persona builder needs server-side tools. That is out of scope for M1 (see M2+), so in M1 that one feature would need search done outside the service or would be unavailable. Today it calls the hosted API through a small dev-server proxy that holds the key. The proxy would point at this service instead.

### 3.2 TextAuditAI

- **What it is:** a single-page writing assistant. The user submits a message (up to 5,000 characters) and free-text tone and content requirements (up to 1,000 characters). They get back a list of small, non-overlapping edits (replace, insert, delete), each with a category and a one-line justification. They then accept or reject each edit.
- **Request pattern:** one call per "generate" click. Single turn, no streaming. The backend validates the returned edit list before the UI sees it. Today the call goes through a headless CLI with a JSON schema and every tool disabled.
- **Latency tolerance:** medium. A person waits behind a spinner, and the app gives up at 60 seconds. The whole request, including queue wait, must finish well under 60 seconds.
- **Output format needs:** strict JSON matching an edit schema. Edits quote text from the input exactly, so the model must follow instructions precisely. Invalid JSON is a hard failure.
- **Expected volume:** one user, roughly 5-50 calls per day. Input about 1,000-1,600 tokens (message, context and instructions). Output a few hundred to about 1,500 tokens.
- **Priority tier:** P0 (admin key).
- **Needs on an open-weight backend:** an HTTP call in place of the CLI. Schema-constrained JSON output. A model good enough to quote spans exactly and keep edits from overlapping (the app already drops bad edits, so occasional misses are tolerable). End-to-end latency under 60 s at P0.
- **M2 relevance:** an agentic, multi-turn version of TextAuditAI is the first M2 target (see section 11).

### 3.3 EnglishUnseenTutorAgent

- **What it is:** an adaptive English-reading tutor for students in grades 1-12, built as a graph workflow. Each session round pre-teaches vocabulary, generates a reading passage at the student's level and asks four questions. It then grades the answers with partial credit, gives feedback and adapts the difficulty. The student profile is kept in a local database.
- **Request pattern:** several sequential model calls per round: vocabulary, passage, questions, then grading. A session has 1-3 rounds by default, so about 5-20 calls per session. Calls are chained, and each depends on the one before. The student waits between steps.
- **Latency tolerance:** medium. A student waits for the passage and the feedback, so up to about 10-30 seconds per step is acceptable. It is not batch work, but a few seconds of queue wait is fine.
- **Output format needs:** JSON for vocabulary lists, questions and grading results. Today these come from prompt instructions and are parsed after the fact (not schema-enforced), so schema-constrained output would make them more reliable. Plain text for passages. It uses two sampling temperatures (higher for creative content, lower for grading), so the API must accept a temperature.
- **Expected volume:** low today, a few sessions per day at most. If students use it directly, several sessions could run at once.
- **Priority tier:** P0 (admin key), per the human's decision that all reference apps use admin keys.
- **Needs on an open-weight backend:** an endpoint its existing framework can talk to through a stock OpenAI-compatible chat client (the code would switch client class). Temperature control. JSON output. Passages of up to about 400 words at a controlled reading level. Output of about 600 tokens per call is enough.

### 3.4 Cross-cutting needs

| Need | DebatingAgents | TextAuditAI | Tutor |
|---|---|---|---|
| Chat messages (system, user, assistant) | yes | yes | yes |
| Schema-constrained JSON | yes | yes (critical) | yes (today prompt-only) |
| Temperature or top-p | no | no | yes |
| Streaming | nice to have | no | no |
| Tools or web search | one feature (M2) | M2 version | no |
| End-to-end latency | seconds per turn | under 60 s | 10-30 s per step |
| Volume | low, bursty | low | low, may have parallel sessions |
| Tier | P0 | P0 | P0 |

### 3.5 Web chat UI (M1.5, first-party client)

This is not a reference repository. It is the service's own browser client, added in v5.

- **Request pattern:** interactive multi-turn chat. Each user message sends one streaming chat-completions request carrying the whole conversation so far, so the prompt grows each turn until it reaches the tier's input limit (6,144 tokens by default).
- **Latency tolerance:** low. A person watches the answer appear. Text should start streaming within a few seconds when the model is warm. Cold starts (up to 5 minutes, NFR-6) need a visible status, not a blank wait.
- **Output format needs:** free text, often with markdown-style formatting (lists, code). No schema-constrained JSON (M1 rejects streaming together with a JSON schema).
- **Expected volume:** low. A handful of conversations a day across the admin and invited users, inside the existing quotas.
- **Priority tier:** set by the key the user enters: P0 for the admin, P1 for invited users. Nothing about the tier changes.

## 4. Scope (M1)

M1 is LLM serving only:

1. An authenticated, OpenAI-compatible chat-completions API serving one general open-weight model. Schema-constrained JSON output is supported. Streaming is included only if the chosen engine provides it cheaply (decided with the engine at Gate 2).
2. A two-tier priority queue: P0 (admin) always first, P1 (invited users) on spare capacity.
3. Per-user identity through hand-issued API keys, each mapped to a tier, quotas and a retention rule. Up to 10 invited keys at launch, configurable up to 100.
4. Usage tracking, per-key quotas and a global cost guard enforced as product rules.
5. Per-tier content retention: admin content kept 30 days, invited-user content not stored by the service, metadata kept 30 days for all.
6. Idle shutdown after a configurable number of minutes, with cold starts accepted.
7. A mock engine so everything runs and is tested on a GPU-less Mac.
8. Packaging and a runbook the human uses to deploy to the gateway host and the engine host of the chosen providers (up to two) (agents never deploy).
9. Docs: API reference, operator guide and onboarding guide for invited users.
10. M2 extension points: the API reserves fields for tools and sessions, and refuses them clearly in M1. The tier model leaves room for a later third tier.

### M1.5 scope (added in v5)

M1.5 adds one thing on top of the delivered M1 and changes nothing in it:

1. A lean, ChatGPT-like web chat UI. It uses only the existing OpenAI-compatible API (`/v1/chat/completions` with streaming, `/v1/models`) and the existing readiness endpoint. Users sign in with their existing M1 API key.
2. No memory. Nothing is stored on the server for the UI, and nothing survives a page reload. The open page holds the current conversation and sends the earlier turns with each request.
3. The same two tiers, keys, quotas, wake limits, budget cap and per-tier retention as M1.
4. User docs updated for the UI (onboarding and operator guides).
5. Requirements FR-35 to FR-53 and NFR-14 to NFR-20. Every M1 requirement (FR-1 to FR-34, NFR-1 to NFR-13) is unchanged, including erratum E-1 (FR-33: `session_id` is accepted but not stored). The only addition to M1 API responses is the `x-lls-tier` header on `GET /v1/models` (FR-46, FR-52).

## 5. Non-Goals

- Proxying, or falling back to, any closed-model API.
- Tool calls, web search, MCP, memory, sessions held on the server, agent loops or multi-agent orchestration (M2+).
- A third tier for open-link users, public signup or self-service key issuance.
- Serving more than one model at a time, or swapping models on demand.
- Training, fine-tuning or hosting adapters for users.
- Embeddings, image, audio or other non-text modalities.
- Any API shape other than OpenAI-compatible chat-completions and model listing (for example legacy text completions or the Anthropic Messages shape).
- High availability, multiple regions, autoscaling across several GPU hosts, Kubernetes, service mesh or managed ML platforms.
- Billing or payments for invited users.
- Any change to the three reference repositories.

**M1.5 non-goals (the web chat UI does not include):**

- Conversation history or memory of any kind: no server-side storage of UI conversations, no history list and nothing kept across reloads. This is deferred to M2 together with `session_id` storage. No browser-only history either (OQ-12 closed: none).
- User accounts, login other than entering an existing API key, signup, password reset or key self-service.
- An admin console in the browser (key management, usage or budget views). These stay on the M1 operator tooling.
- Tool calls, web search, file or image upload, voice, or agent features in the UI (M2+).
- Structured-output (JSON schema) mode, a model picker, or system-prompt and sampling controls in the UI.
- A native desktop or mobile app, or offline use.
- A new host, a new long-running service, or a third-party CDN, font, analytics or telemetry service.

## 6. User Stories

- **US-1:** As the admin, I want my requests to run before any invited user's queued request so that my apps feel responsive even when invited users are active.
- **US-2:** As the admin, I want to ask for JSON that matches a schema and get either valid JSON or a clear error so that my apps never parse broken output as a success.
- **US-3:** As the admin, I want a hard monthly spend limit, set in advance and enforced outside the service by the provider or the billing arrangement, with the service's own meter as a second layer, so that a runaway client, an invited user or a service fault cannot surprise me with a bill.
- **US-4:** As the operator, I want to add, change the quotas of and revoke an invited user's key without redeploying so that sharing access is cheap and reversible.
- **US-5:** As the operator, I want per-user usage (requests, tokens, compute time, queue wait) so that I can see who uses what and tune limits.
- **US-6:** As the operator, I want to deploy and tear down the service from one runbook so that hosting stays a short, repeatable human step.
- **US-7:** As an invited user, I want clear errors with a retry hint when I am over quota or the service is busy with admin work so that my client can back off correctly.
- **US-8:** As the app developer, I want an OpenAI-compatible API so that moving an app over is mostly a configuration change with a stock client library.
- **US-9:** As the admin, I want the stored content of my requests for 30 days so that I can debug bad outputs from my apps.
- **US-10:** As an invited user, I want my prompts and completions not stored by the service, and to be told that prompts are processed by a third-party GPU provider, so that I can trust the service with my text.
- **US-11:** As the operator, I want the service to shut down when idle and come back on demand so that I do not pay for an idle GPU.
- **US-12:** As a contributor, I want the whole service to run and pass its tests on a GPU-less laptop with a mock engine so that development needs no cloud resources.

M1.5 (web chat UI):

- **US-13:** As a chat user, I want to open a chat page by URL and enter my existing key so that I can talk to the model without installing anything or writing code.
- **US-14:** As a chat user, I want answers to stream in, with a Stop button, so that I can read as it writes and stop a bad answer without wasting quota or GPU time.
- **US-15:** As a chat user, I want plain-language messages when the model is starting, the service is busy or I am over a limit, with when to retry, so that I know whether to wait or come back later.
- **US-16:** As a chat user, I want to be told clearly what is kept (by tier) and that my conversation disappears on reload, so that I am not surprised by data kept or lost.
- **US-17:** As the admin, I want the chat page to add no host, service, stored data or bill so that the service stays as lean and cheap as M1.

## 7. Functional Requirements

Priority: **Must** = needed for M1 acceptance; **Should** = in M1 unless the design shows it costs too much (decided at Gate 2).

**Generation API (OpenAI-compatible)**

- **FR-1 (Must):** The service exposes `POST /v1/chat/completions` following the OpenAI-compatible chat-completions shape. It accepts an ordered list of messages with roles system, user and assistant, a model identifier and a max output tokens value, and returns the generated text, the finish reason and prompt and completion token counts in the standard response fields. *Serves: all.*
- **FR-2 (Must):** The endpoint accepts optional `temperature` and `top_p`. When they are left out, the model's configured defaults apply. Other standard request fields the service does not support are either ignored as documented or rejected with the unsupported-feature error; the API reference lists which. *Serves: Tutor; DebatingAgents relies on the defaults.*
- **FR-3 (Must):** A request can ask for structured output with a JSON schema through the standard `response_format` field. The successful response is then JSON that parses and validates against that schema. If the service cannot produce valid output, it returns an explicit error and never a success containing invalid JSON. *Serves: all; critical for TextAuditAI.*
- **FR-4 (Must):** A reference-app-shaped request built with a stock OpenAI-compatible client library succeeds by changing only the base URL, API key and model name. *Serves: all.*
- **FR-5 (Should):** If the engine chosen at Gate 2 provides streaming at little extra cost, a request can set `stream: true` and receive tokens as server-sent events as they are generated, with token usage available at the end. If not, streaming is deferred to a later version, and `stream: true` is rejected with the unsupported-feature error. *Serves: DebatingAgents, invited users.*
- **FR-6 (Must):** `GET /v1/models` returns the one model the service serves and its maximum context length. *Serves: all.*
- **FR-7 (Must):** Each request is checked against configurable limits for input tokens and output tokens (overall and per tier). A request over a limit is rejected before it is queued, with a 4xx error naming the limit. *Serves: all; cost control.*
- **FR-8 (Must):** Every error response uses one documented JSON shape compatible with the OpenAI-style error object, with a stable machine-readable code and a human-readable message. At minimum there are distinct codes for: unauthenticated, forbidden, invalid request, unsupported feature, quota exceeded, queue full, queue wait timeout, model warming or unavailable, generation timeout, structured output failure, budget cap reached and internal error. Rate-limit, quota, queue, warming and budget errors include a retry-after hint. *Serves: all.*

**Access**

- **FR-9 (Must):** Every endpoint except liveness and readiness requires an API key sent as a bearer token in the standard header. A missing or invalid key returns 401. Keys never appear in URLs or logs. *Serves: all.*
- **FR-10 (Must):** Each key maps to a user identity and a tier (P0 admin or P1 invited). The tier comes from the key only: a request cannot raise or choose its tier. Each key also carries quota settings and follows its tier's retention rule. *Serves: all.*
- **FR-11 (Must):** The operator can create, list, change the quotas of, and revoke keys without a redeploy or code change. A revoked key is refused within 60 seconds. A newly created key's secret value is shown to the operator once. *Serves: admin, invited users.*
- **FR-12 (Must):** The maximum number of active invited keys is a configuration value, 10 by default, and can be raised to at most 100 without a code change. Creating a key beyond the configured maximum is refused with a clear message. *Serves: operator.*

**Priority queue**

- **FR-13 (Must):** P0 requests always dispatch before any queued P1 request. No P1 request is ever promoted to P0 or started ahead of a queued P0 request. P0 requests run first-in, first-out among themselves. *Serves: all.*
- **FR-14 (Must):** P1 requests start only when there is spare capacity: no P0 request is queued and an engine slot is free. Within P1, ordering may use aging (longer-waiting requests move ahead of newer ones) and fairness across keys, so that one invited key cannot starve the others. Aging never moves a request into or ahead of P0. *Serves: invited users.*
- **FR-15 (Must):** Each tier has a configurable maximum queue depth and maximum queue wait. A P1 request arriving when the P1 queue is full is rejected immediately. A request that waits longer than its tier's maximum is removed and failed. Both cases return the matching error code with a retry-after hint. A delayed P1 request that starts within its wait limit gets a normal (late) response. Defaults, as approved at Gate 2 (GQ-2): P0 max wait 300 s and max depth 20; P1 max wait 120 s and max depth 10. The P0 wait also covers an engine cold start (FR-27). On the recommended GPU engine host there are 4 engine slots, of which P1 may hold at most 3 (one kept free for P0); the slot count is a deployment setting and its value of 4 is confirmed with the hosting decision at Gate 2. *Serves: all.*
- **FR-16 (Must):** If a client disconnects or cancels, its queued request is removed from the queue. A running request is stopped wherever the engine allows it. Either way, the capacity is released. *Serves: all; cost control.*
- **FR-17 (Must):** A configurable maximum total time applies to each request. A client may set a shorter one, but never a longer one. *Serves: TextAuditAI (60 s budget), all.*
- **FR-18 (Must):** A running request is never preempted (killed or paused) in M1. Priority affects only which queued request starts next. *Serves: all.*
- **FR-19 (Must):** Tiers are defined in configuration as an ordered list with per-tier queue limits, quota defaults and retention. M1 ships with exactly P0 and P1. Adding a lower tier later must not require changing the API shape. *Serves: future open-link tier.*

**Usage and cost**

- **FR-20 (Must):** For each key, the service records the request count, input and output tokens, queue wait time and generation time. Outcomes are recorded too, including rejections by reason. These counters survive a service restart. *Serves: admin.*
- **FR-21 (Must):** Per-key quotas are enforced: requests per minute and tokens per day. Defaults for invited keys are 10 requests per minute and 100,000 tokens per day. Admin keys have no per-key quota by default. Every limit is configurable globally per tier and per key. A request over quota is rejected with the quota error and the time the quota resets. **P1 wake limits:** each invited (P1) key may trigger at most 2 engine-host wakes per day (using an already-awake engine host does not count; failed or cancelled wakes do count), and P1 traffic as a whole has an awake allowance of about 2 hours of engine-host time per day. Once the allowance is used up, P1 requests get `rate_limit_exceeded` with a retry-after at the next day, and P1 requests no longer extend the idle timer. Admin (P0) keys are exempt from both limits; only the monthly cap (FR-22) and the maximum awake time `HOST_MAX_UPTIME_H` (FR-27) apply to them. Every wake is audit-logged with the triggering key ID, and engine-host GPU-seconds are counted per key. Every figure is configuration with no code change: wakes per key per day, the P1 awake allowance, `IDLE_MINUTES`, `HOST_MAX_UPTIME_H` and the 70/85/100% budget stage thresholds. *Serves: invited users, admin.*
- **FR-22 (Must):** Spend is limited in two layers. **Layer 1 (external cap):** a monthly hard cap of $20 is set in advance outside the service, enforced by the provider or the billing arrangement (for example prepaid credit with auto-pay off, or a provider action that stops the billed host). The cap value is configurable up to a ceiling of $50/month, and overshoot past the configured cap must stay within 10% (for example $22 on $20); the deployment's worst-case overshoot is stated in the cost ADR. **Layer 2 (service meter):** the service tracks estimated spend for the current month (including idle hosting and engine-awake time) against the same cap, with a warn threshold at 70% and an invited-user (P1) cutoff at 85%, both configurable. At the warn threshold, a status appears in the usage report and the readiness response. At the P1 cutoff, P1 requests are refused with the budget error and P0 continues. At 100% (behavior A1, refined by GQ-9 option a), the gateway stays up and refuses all new generation, P0 and P1, with `budget_cap_reached` and a retry-after at the start of the next month; running requests finish within `REQUEST_TIMEOUT_S`; the cap state is persisted so it survives a restart; and the GPU engine host (pod) is terminated. In no case are admin requests refused while invited ones are served. *Serves: admin.*
- **FR-23 (Must):** The operator can get a usage report per key and in total, for a chosen day or month, as JSON, including the current cost estimate and both thresholds. *Serves: admin.*
- **FR-34 (Must):** The service emails the admin when the in-service meter (FR-22 layer 2) crosses each budget stage: warn (70%), P1 cutoff (85%) and cap (100%). At most one email is sent per stage per month, with no repeats. Each email states the stage, the month-to-date cost estimate, the cap, and what happens next (for example, how to raise the cap). The recipient and every delivery setting (for example `ALERT_EMAIL_TO`, the sender and the SMTP settings) come from environment variables listed in `.env.example`; no real address or credential is in the repository. Alerts are off when the recipient is empty, and local tests use a mock sender. A failed email is logged and retried a few times, and never blocks or changes request handling or the cap. *Serves: admin.*

**Data retention**

- **FR-24 (Must):** Retention is set per tier in configuration. Defaults: P0 stores prompt and completion content for 30 days for debugging; P1 prompt and completion content is not stored by the service anywhere (not in logs, stores or error reports); request metadata (time, key ID, tier, model, token counts, queue wait, duration, outcome) is kept 30 days for every tier. Data past its retention period is deleted automatically. *Serves: admin, invited users.*
- **FR-25 (Must):** The operator can look up stored P0 content by request ID or time range, and can purge it early. *Serves: admin.*

**Operations**

- **FR-26 (Must):** A liveness endpoint reports that the process is up. A readiness endpoint reports whether the model is loaded and the service can take work. While the model is loading, generation requests either wait in the queue (within the queue-wait limit) or get the model-warming error with a retry-after hint. No queued request is silently dropped. *Serves: all.*
- **FR-27 (Must):** After a configurable number of idle minutes (N, default 15), the service releases the billed engine host (it is stopped or terminated). The gateway stays up, so the next request starts the engine host again without operator action; requests that arrive while it wakes either wait in the queue (within their tier's queue-wait limit) and then complete, or get the model-warming error with a retry-after hint. The engine host is also released after a configurable maximum awake time (default 8 hours), even if it is busy, after running requests finish within their limits. If the chosen platform makes always-on cheap, the operator may disable idle shutdown by configuration. *Serves: admin, operator.*
- **FR-28 (Must):** All configuration (model choice, limits, tiers, quotas, retention, budget, idle minutes, model cache path, ports) is set through environment variables or a config file referenced by one. Every variable is listed in a committed `.env.example` with placeholder values. No secret is committed. *Serves: operator.*
- **FR-29 (Must):** The service can run with a mock engine that needs no GPU and no model weights. The full automated test suite, including priority-ordering, quota and retention tests, passes on a GPU-less Mac with it. *Serves: development.*
- **FR-30 (Must):** Model weights are never stored in the repository. Their cache location is configurable, and by default it is the engine's standard cache or `~/.cache/lean-llm-serve/models/`. *Serves: operator.*
- **FR-31 (Must):** The repository has the packaging needed to run the service on the gateway host and the engine host of the chosen providers (up to two). It also has a human-run deploy and teardown runbook, `deploy/RUNBOOK.md`, that names every step that creates or bills cloud resources. Agents never run those steps. *Serves: operator.*
- **FR-32 (Must):** User-facing docs cover the API reference (every endpoint, field and error code), an operator guide (configuration, keys, limits, retention, idle shutdown, usage, budget) and an invited-user onboarding guide (including the retention promise that content is not stored by the service, the disclosure that prompts are processed by a third-party GPU provider, and busy-service behavior). *Serves: all personas.*

**M2 extension points (reserved, not implemented)**

- **FR-33 (Must):** The OpenAI-compatible tool fields (tool definitions, tool-call and tool-result messages) are recognized and, in M1, rejected with the unsupported-feature error. A client-supplied session or conversation ID field is accepted and recorded in the request metadata, but it has no effect on generation. *Serves: M2 readiness.*

**Web chat UI (M1.5)**

Priority for this group: **Must** = needed for M1.5 acceptance; **Should** = in M1.5 unless the M1.5 design shows it costs too much (decided at the M1.5 Gate 2). *Serves:* chat users (admin and invited) unless stated otherwise.

- **FR-35 (Must):** A user opens the chat UI at one documented HTTPS address in a supported browser (NFR-18). The documented address is the full `https://<gateway-ip>/<path>` URL. There is no HTTP-to-HTTPS redirect in M1.5, so `http://` addresses are not supported. Nothing is installed and there is no signup. The existing gateway serves the UI from its own origin under one fixed path, not a catch-all at `/` (OQ-15 closed: a); the exact path is a design decision. **Exception to FR-9 (FR-9 text unchanged):** a browser cannot send a bearer token when it first opens a page, so the UI's static files (page, scripts, styles, icons) load without a key. They hold no data, no secret and nothing specific to a user. FR-9 still applies to every API route.
- **FR-36 (Must):** Before the first message, the UI asks for an existing M1 API key in a masked field. The key is sent only as the bearer token on requests to the gateway. It is never put in a URL, the page title, browser history, console output or logs, and never sent to any other origin. The page keeps the key in page memory only: never in sessionStorage, localStorage, cookies or any other browser storage, so it is gone on reload or tab close and must be entered again. The masked field allows the browser's own password manager to fill it (OQ-11 closed: a). A "Forget key" control clears the key and the conversation. On `unauthenticated` (401) the UI asks for the key again and keeps the message the user typed.
- **FR-37 (Must):** The UI is an ordinary API client. It uses only `POST /v1/chat/completions`, `GET /v1/models` and the unauthenticated readiness endpoint. It has no private or privileged route, cannot choose or raise its tier, and is subject to the same quotas, wake limits, budget stages and retention as any client of that key. It sends no tool fields and no session or conversation ID.
- **FR-38 (Must):** The user writes a message and sends it with a Send button. On desktop the Enter key also sends (Shift+Enter adds a new line). On touch devices only the Send button sends, and Enter adds a new line. The UI shows the conversation as a thread of user and assistant turns. With each request it sends the full current conversation (earlier user and assistant turns, in order) as the `messages` list.
- **FR-39 (Must):** Every chat request uses `stream: true`. Assistant text appears progressively as chunks arrive, and the turn is marked complete when the stream ends. If the finish reason shows the output limit was reached, the turn carries a visible "cut off at the length limit" note.
- **FR-40 (Must):** While a request is waiting or streaming, a Stop control cancels it by closing the connection, so the service removes or stops it and frees the capacity (FR-16). Any partial text stays visible, marked as stopped. On the deployed service, stopping generation on the GPU host is best effort, as FR-16 allows. Each page has at most one request in flight, and Send is disabled until it finishes or is stopped.
- **FR-41 (Must):** A "New chat" control clears the conversation in the page. The service stores nothing for the UI: no UI-specific table, file, endpoint, cookie or server-side session. Normal M1 per-tier handling of each chat request (FR-24) still applies. The page keeps no history in the browser either: reloading or closing the page discards the conversation (OQ-12 closed: a).
- **FR-42 (Must):** Every error code in FR-8 is shown as a short plain-language message. For codes that carry a retry-after, the message says when to retry. After any error, the user's message is kept so they can retry without retyping. An error frame in the middle of a stream, or a dropped connection, keeps the partial text, marks the turn as failed and offers a retry. When the conversation exceeds the input limit (`request_too_large`), the UI shows a clear "this conversation is too long, start a new chat" message with a New chat control, plus a one-click "continue with recent turns only" option. That option drops the oldest turns until the conversation fits and shows a visible note in the thread that earlier turns were left out. It happens only when the user clicks it, never automatically, and nothing is stored (OQ-16 closed: c). The "too long" message follows the server's own check, which may be conservative near the limit (for example while the engine is asleep, a conversation close to the limit can be refused and then accepted once the engine is warm).
- **FR-43 (Must):** After the key is accepted, the UI shows the served model's name (from `GET /v1/models`) and whether the model is ready, starting or asleep (from readiness). Until the first text of an answer arrives, the UI shows a waiting status with the elapsed time and says a cold start can take up to about 5 minutes. On `model_warming` the UI shows "starting the model" with a countdown and retries automatically after the retry-after hint (OQ-14 closed: a). Any automatic retry runs only while readiness reports the engine as starting (`waking`). If readiness reports `asleep` after a wake was seen (the wake failed or timed out), automatic retry stops and a manual Retry is offered, so an automatic retry never starts a new wake. Automatic retry also stops within the NFR-6 cold-start limit plus the retry-after hint and can be cancelled with Stop. Readiness is polled only while a request is waiting, never continuously.
- **FR-44 (Must):** Model output and user text are never interpreted as HTML or script. They are shown as a safe markdown subset (paragraphs, lists, bold and italic, inline code, code blocks, links) with raw HTML shown as text and no syntax highlighting (OQ-13 closed: b). Links in model output are never followed or prefetched automatically. A link opens only on a click, in a new tab with no referrer and no opener.
- **FR-45 (Must):** The page loads every asset (scripts, styles, fonts, icons) from its own origin. At run time it contacts only the gateway API. There is no CDN, external font, analytics, telemetry or error-reporting service.
- **FR-46 (Must):** The UI shows the tier the key got and a short data notice that matches it. The tier comes from the `x-lls-tier` response header, which `GET /v1/models` also returns (an additive header allowed by FR-52), so the tier is known as soon as the key is accepted and before the first answer, even during a cold start. The notice says: for admin (P0), the messages and answers of completed turns are stored by the service for debugging (stopped or failed turns are not), for the configured P0 content-retention period in days, which the server supplies to the page (not a fixed "30 days"; 30 is only the default, FR-24); invited (P1) content is not stored by the service; prompts are processed by a third-party GPU provider; the conversation is lost on reload. Admin UI chats stay under M1 retention unchanged (OQ-17 closed: a).
- **FR-47 (Should):** Each completed assistant turn has a Copy control that copies its raw text.
- **FR-48 (Should):** A Regenerate control resends the conversation up to the last user message and replaces the last assistant turn.
- **FR-49 (Should):** If the conversation is not empty, the browser asks for confirmation before the page is reloaded or closed. On iOS Safari this is best effort, because that browser does not reliably show the prompt.
- **FR-50 (Must):** The UI behaviors in FR-36 to FR-46 are covered by automated tests that run in the existing quality gate on a GPU-less Mac with the mock engine and no network access. The UI's logic (for example stream parsing, error mapping, the retry rule and markdown escaping) may be tested with a JavaScript runtime already on the Mac, using only its built-in test runner and no packages, run from the existing Python test suite. The service-side behaviors (response headers, asset size, external-URL scan, Stop against a real local server process, data-store checks) are tested in Python. Behaviors that only a real browser can check (DOM and keyboard behavior, NFR-18 browser support and NFR-19 accessibility) are on a written manual checklist in the repository. Agents write the checklist and mark it as a human runbook step. The human runs it at first deploy of M1.5, like SM-8 and NFR-16; it does not block M1.5 Release-ready. The test tooling must stay within D3 and D10: browser automation tools (for example Playwright) are used only if the human approves them under D10.
- **FR-51 (Must):** The invited-user onboarding guide and the operator guide gain a chat UI section: the address, how the key is entered and held, that nothing is kept across reloads, what the tier-specific data notice means, cold-start and busy behavior, and the error messages. The address is given as the full `https://<gateway-ip>/<path>` URL (FR-35). The API reference changes only if the M1.5 design adds a route or header (it documents the `x-lls-tier` header on `GET /v1/models`, FR-46).
- **FR-52 (Must):** Adding the UI changes no M1 API behavior, error code, limit, default or configuration meaning, and the existing M1 automated test suite passes without changes to its assertions. The UI's static files are served under one fixed path (not a catch-all at `/`), so unknown routes keep the M1 JSON 404 error. The only allowed addition to M1 API responses is the `x-lls-tier` header on `GET /v1/models` (FR-46); security headers apply to UI responses only (NFR-20). Deploying M1.5 needs no new cloud resource, paid item, provider credential or secret beyond M1's. *Serves: admin, all M1 clients.*
- **FR-53 (Should, added at Gate 1 approval):** The UI displays Hebrew and mixed Hebrew/English text readably, for example by setting each message's text direction automatically from its content, in both user and assistant turns and in the input box. This is in M1.5 only if the M1.5 design finds it low effort and low risk; otherwise the architect records why in the M1.5 ADR and it is skipped. It adds no dependency beyond D3 and changes no other requirement.

## 8. Non-Functional Requirements

Latency targets apply to a warm service on the chosen hosting, measured at the service boundary.

- **NFR-1 Service overhead:** excluding generation time, the service adds at most 50 ms p95 per request (auth, quota check, queueing with an empty queue, response). Measured locally with the mock engine at 20 concurrent requests.
- **NFR-2 Priority latency:** with any number of P1 requests queued, a new P0 request starts within the time it takes for one engine slot to free up. With the mock engine at 50 queued P1 requests, 100% of P0 requests start before any P1 request that was queued earlier and still waiting. Measured by a local load test.
- **NFR-3 Throughput floor:** on the chosen deployment, warm, a single request generates at least 30 output tokens per second. With the chosen model this lets a TextAuditAI-shaped request (about 1,600 input tokens, 1,500 output tokens, schema-constrained) finish in 60 s or less at p95 when no other P0 work is queued.
- **NFR-4 Interactive responsiveness:** warm, a DebatingAgents-shaped moderator decision (JSON, 256 output tokens max) finishes in 10 s or less at p95. If streaming is in scope, time to first token for a P0 request with no P0 queue is 2 s or less at p95.
- **NFR-5 Concurrency:** the service handles at least 4 simultaneous in-flight requests (if the engine supports batching) and accepts at least 100 queued requests without errors or memory growth over 10 minutes of sustained load. Measured with the mock engine.
- **NFR-6 Cold start:** the engine host is ready to generate within 5 minutes of the wake being triggered. The first request after idle shutdown either finishes within its limits or receives the model-warming error with a retry-after hint. It never hangs past its timeout.
- **NFR-7 Idle cost:** monthly cost when no requests are made (gateway up, engine host released) stays at or below $2.
- **NFR-8 Active cost:** monthly spend never goes past the external cap (FR-22 layer 1, within its approved overshoot margin). The service's own estimate stops new generation no later than the point where it reaches the cap, plus the cost of the requests already running at that moment.
- **NFR-9 Footprint:** the M1 deployment runs on an always-on gateway host (the service plus the one embedded or file-based store, which holds keys, usage, metadata and P0 content) and an on-demand engine host (the inference engine only). Each host runs at most one long-running process or container, besides a one-shot certificate-renewal job on the gateway. No other services. The gateway is the wake component for the engine host; its reason is recorded in the hosting ADR.
- **NFR-10 Availability:** there is no uptime SLA in M1. After a crash, the service restarts automatically within 2 minutes. Requests that were queued or running when it crashed fail with a retriable error and are not silently lost. Usage counters lose at most the last 60 seconds of data.
- **NFR-11 Scale headroom:** with 100 keys configured, the mock-engine tests for auth, quotas, priority and NFR-1 overhead pass without code changes.
- **NFR-12 Local test time:** the full automated test suite runs on a GPU-less Mac with the mock engine in 5 minutes or less, without network access to model hubs or cloud APIs.
- **NFR-13 Secret hygiene:** no API key, token or credential appears in the repository, in logs, in stored content or in error responses. This is checked by an automated secret scan in the quality gate.

**Web chat UI (M1.5).** NFR-1 to NFR-13 still hold with the UI in place.

- **NFR-14 UI footprint:** the UI adds no host, no long-running process or container, no data store and no external service. NFR-9 still holds as written. Any new runtime dependency or front-end build toolchain or framework has a one-line reason in an M1.5 ADR (D3).
- **NFR-15 UI size:** everything the page loads at first visit totals 100 KB or less, uncompressed. This is a proposed value; the M1.5 ADR may revise it at Gate 2 with a reason.
- **NFR-16 UI load time:** served by the local service with the mock engine, the page is ready for key entry within 1 s of the navigation starting. On the deployed gateway, over a typical home broadband connection with an empty cache, it is ready within 3 s (measured at first deploy).
- **NFR-17 Streaming display:** with the mock engine streaming a 1,500-token answer, each chunk appears on screen within 100 ms of arriving, and the input box and Stop stay responsive throughout. This also holds in a 50-turn conversation that is close to the input limit.
- **NFR-18 Browser support:** all Must features work in the current stable versions of Chrome, Firefox and Safari on desktop, and in Safari on iOS and Chrome on Android. The layout is usable from 360 px width up, with no horizontal scrolling.
- **NFR-19 Accessibility:** every Must control can be used by keyboard alone, has an accessible label and a visible focus state. Status changes (waiting, warming, error, done) are announced to screen readers. This is checked against a written checklist.
- **NFR-20 Page hardening:** the UI's responses (its static files only, not the M1 API responses, per FR-52) carry a content security policy that loads scripts, styles and images only from the page's own origin, allows network connections only to its own origin (which also enforces FR-36 and FR-45), forbids inline script and `eval`, and blocks all framing. They also tell the browser not to guess content types, to send no referrer and to refuse framing. The page sets no cookies. The exact header values are set in the M1.5 design. This is checked by an automated test of the response headers.

## 9. Priority and Access Policy

**Who can access.** Only holders of a valid API key issued by hand by the admin. There is no signup. The admin holds one or more P0 keys, used by all the reference apps. Invited users are up to 10 people the admin knows personally, each with their own P1 key. The cap on invited keys can be raised to 50, or 100 at most, through configuration only. Unauthenticated requests are refused.

**Tiers:**

| Tier | Meaning to users | Who gets it |
|---|---|---|
| **P0 - Admin** | Always runs first. Never waits behind an invited user's queued request. | The owner's keys only (including all reference apps). |
| **P1 - Invited** | Served when there is spare capacity. When the admin is busy, requests are delayed (a late response within the queue-wait limit) or rejected with a retry-after hint. | Invited users. |
| *(reserved) open-link* | Not in M1. A possible later tier below P1 for anyone with a shared link. | Nobody in M1. |

**How a request gets its priority.** From its key only. A request cannot choose or raise its tier. The tier in effect and the queue wait are returned on each response so callers can see how they were treated.

**Fairness and starvation.** P0 is strict. Within P1, requests may age and the scheduler may share capacity fairly across invited keys, but nothing is ever promoted to P0 or ahead of an admin request. Under sustained admin load, invited users may get only retry-after errors. That is accepted behavior.

**Quotas and usage limits.** Defaults per invited key: 10 requests per minute and 100,000 tokens per day. Admin keys have no per-key quota by default, but they count toward the global budget. Every limit is configurable per tier and per key without a redeploy, and is reported in usage.

**Wake limits (invited users only).** Each invited key may wake the engine host at most 2 times per day (joining an already-awake engine host does not count; failed or cancelled wakes do). P1 traffic as a whole gets about 2 hours of engine-host awake time per day; after that, invited users get `rate_limit_exceeded` with retry-after the next day, and their requests no longer keep the engine host awake. The admin is exempt from both; only the monthly cap and the maximum awake time (`HOST_MAX_UPTIME_H`) apply. Every wake is audit-logged with its key ID, and GPU-seconds are counted per key. All these figures, plus `IDLE_MINUTES` and the 70/85/100% budget stages, are configuration.

**Cost limits as product rules.**

1. The monthly hard cap is $20, set in advance outside the service and enforced by the provider or the billing arrangement (external cap). It can be raised by configuration and billing setup to at most $50. Overshoot of up to 10% past the configured cap is accepted. Paid items other than compute need the admin's explicit approval.
2. The service's own meter is a second layer against the same cap. At 70% (warn), the operator sees a status in the usage report and the readiness response; service is unchanged. At 85%, invited users (P1) are cut off; admin (P0) continues.
3. At 100% (A1, refined by GQ-9 option a), the free gateway stays up and refuses all new generation, admin included, with `budget_cap_reached` and retry-after at the next month; running requests finish within `REQUEST_TIMEOUT_S`; the cap state is persisted; and the GPU engine host is terminated. Invited users are always cut off no later than admin users.
4. Hosting costs while idle count toward the budget (idle-cost target $2/month, NFR-7). The engine host is released after 15 idle minutes by default and after at most 8 hours awake; the gateway stays up. Always-on is acceptable if the chosen platform makes it cheap.

**Data policy.** Prompts and completions are handled only to serve the request. Admin (P0) content is stored 30 days for debugging. Invited-user (P1) content is not stored by the service; invited users are told that prompts are processed by a third-party GPU provider. Metadata is kept 30 days for all tiers. All retention periods are configurable per tier.

**Web chat UI (M1.5).** The policy does not change. The UI is just another client of a key. It uses the same keys and the same two tiers, with no UI-only account, tier or key type. Quotas, wake limits, the budget cap and stages, and per-tier retention apply exactly as above. An admin chatting in the UI is P0 (messages and answers stored for the configured P0 period, 30 days by default). An invited user is P1 (not stored by the service). The UI tells users this (FR-46).

## 10. Success Metrics

- **SM-1:** For each reference use case, a replay harness in this repository (not in the reference repos) sends requests shaped like that app's real requests against the deployed service. 100% of schema-constrained responses are valid against their schema across 50 runs per shape.
- **SM-2:** TextAuditAI-shaped requests finish in 60 s or less in at least 95% of 50 runs on the deployed, warm service. At least 80% of the edits returned pass the app's own edit-validation rules (exact quote, unique and non-overlapping). This is measured by reimplementing those rules from the documented contract, not by running the app.
- **SM-3:** In the local priority load test (NFR-2), P0 ordering is correct in 100% of trials, no P1 request ever starts ahead of a queued P0 request, and no request is lost.
- **SM-4:** Actual spend in the first full month of use is at or below the approved hard cap, and idle cost is at or below the target in NFR-7.
- **SM-5:** The admin can onboard an invited user (create key, set quota, hand over docs) in 10 minutes or less without a redeploy, and can revoke them in 1 minute or less.
- **SM-6:** A first deploy from the runbook by the admin takes 60 minutes or less of hands-on time, and teardown leaves no billed resources behind.
- **SM-7:** In a retention test, no P1 prompt or completion text is found in any log or store, and P0 content and all metadata older than the configured period are gone.
- **SM-8 (M1.5):** An invited user who has only the onboarding guide and a key opens the UI and gets a streamed answer from a warm service within 3 minutes. This is checked once by the admin at first deploy and once locally with the mock engine.
- **SM-9 (M1.5):** The page makes no request to any origin other than the gateway. **Automated:** a test confirms the UI responses carry the own-origin-only connection policy (NFR-20), and a static scan finds no absolute external URL in the UI files. **Manual:** a browser network-panel check on the manual checklist (FR-50) shows only gateway requests during a chat session. **Also automated:** after a UI chat session, the data store holds nothing beyond what the same requests from a non-UI client would produce under FR-24.
- **SM-10 (M1.5):** In the local mock-engine test against a real local server process, pressing Stop frees the engine slot or removes the queued request within 2 s, in 100% of 20 trials.

## 11. Roadmap

### M1 - LLM serving (in scope for this PRD)

Everything in the section 4 M1 list and FR-1 to FR-34: OpenAI-compatible chat-completions serving of one open-weight model with schema-constrained JSON, a two-tier priority queue (admin first, invited users on spare capacity), hand-issued keys with quotas, per-tier retention, an external spend cap with an in-service meter, idle shutdown of the engine host, usage reporting, a mock engine, packaging and a runbook for the gateway and engine hosts, and docs. Built only after this PRD is approved (Gate 1) and the design is approved (Gate 2). Delivered (release-ready 2026-11-21).

### M1.5 - Web chat UI (in scope for this PRD, added in v5)

This milestone comes after M1 and before M2. It is a lean, ChatGPT-like browser chat page on top of the existing API, with streaming, the same keys and tiers, and no memory (section 4 M1.5 scope, FR-35 to FR-53, NFR-14 to NFR-20). Built only after PRD v5 is approved (Gate 1) and the M1.5 design is approved (Gate 2). That design adds new ADRs only for what M1.5 adds (how the UI is served, the front-end stack). ADR-0001 to ADR-0007 stay accepted unless a short amendment is needed.

**What M1.5 must avoid blocking for M2:** the page keeps its conversation as a plain ordered list of messages. That lets M2 later add a session ID, server-side history and memory, and the display of tool calls and results, without a rewrite. M1.5 builds none of these, sends no `session_id` (erratum E-1 stays), and adds no server-side state that M2's memory design would have to work around.

### M2+ - Agentic application support (direction, not requirements)

This list is direction only. None of it is built until the human approves an M2 PRD revision.

- **Memory management:** conversation and session state held on the server, summarization or windowing for long contexts, and possibly per-user long-term memory (which may need embeddings).
- **Tool calls:** model-issued tool calls with a runtime that executes them: web search, local tools, and connections to MCP servers. Includes the sandboxing and permission model for tools.
- **Multi-turn agent loops:** the service drives plan, act and observe cycles for a client, with step limits and budgets per loop.
- **Multi-agent setups:** several agent roles that share or pass context. Covers patterns like DebatingAgents' moderator and speakers, run on the server side.
- **First target:** an agentic, multi-turn version of TextAuditAI. For example, iterating on a rewrite across turns while keeping the user's accepted and rejected edits as memory, and optionally checking facts or style references through tools.
- **Also unblocked by M2:** DebatingAgents' web-search persona builder.
- **Chat UI history and memory:** the M1.5 UI gains conversation history and memory through the M2 memory feature and `session_id` storage (human decision, 2026-11-21).

**Later, not tied to M2:** a third tier for open-link users (below P1), streaming if deferred from M1, and a second model if SM-1 or SM-2 shows a gap.

**What M1 must avoid blocking:**

1. The API shape must be able to carry tool definitions, tool calls and tool results, and session IDs, without a breaking change (FR-33).
2. The priority queue and scheduler must accept work from an in-process caller (a future agent runtime) as well as from HTTP. An agent loop's many model calls must be able to share one tier, one budget and one usage record.
3. Usage and budget accounting must be able to attribute many model calls to one session or loop.
4. The chosen model and engine should support tool-call-style output and long contexts (at least 16k tokens), even though M1 does not use tool calls.
5. Nothing in M1 should assume requests are stateless forever. For example, the storage for usage data should not rule out adding session state later.
6. Tiers are configuration, not code, so a lower open-link tier can be added later without changing the API (FR-19).

## 12. Assumptions

- **A-1:** The owner is the admin and the operator, and the only person who issues keys.
- **A-2:** Invited users are at most 10 people the admin knows personally at launch, growing to 100 at most. They are trusted to some degree, not anonymous members of the public.
- **A-3:** The workloads are English text. Prompts are a few thousand tokens at most, and outputs are about 1,500 tokens at most.
- **A-4:** One GPU engine host, woken on demand, behind one always-on gateway host, running one general model, is enough for the expected load. The two hosts may be at up to two providers.
- **A-5:** The hosting providers, inference engine, the specific model, the language and stack and the external cap mechanism are chosen by the human at Gate 2 from architect ADRs. This PRD constrains them only through the requirements above. The cap value ($20), overshoot margin (10%), behavior at cap (A1), idle N (15 min), maximum awake time (8 h), cold-start limit (5 min) and idle-cost target ($2) come from the human's Gate 2 answers and the proposed ADRs, and are fixed here as product rules.
- **A-6:** An open-weight model that fits the budget can produce TextAuditAI-quality edits. SM-2 tests this. If it fails, model choice or budget will be revisited.
- **A-7:** Moving any reference app to this service happens outside this project.
- **A-8:** Cold starts of several minutes (up to the NFR-6 limit) after idle shutdown are acceptable to the admin.
- **A-9:** No domain name is needed. HTTPS uses a certificate issued for the gateway's public IP address (approved at Gate 2, GQ-3). This closes the v2 DNS prerequisite (R-A-4).
- **A-10:** NFR-3 and NFR-4 are expected to be met warm on the recommended engine host (estimate from second-hand benchmarks, unverified until measured at first deploy). If measurement shows a gap, a PRD change request is raised.
- **A-11 (M1.5):** current browsers accept the gateway's Let's Encrypt IP-address certificate (A-9) for a web page just as API clients do, so the UI needs no domain name. This is checked at first deploy. If it fails, a PRD change request is raised.
- **A-12 (M1.5):** UI use is light (a handful of conversations a day) and fits within the existing quotas, wake limits and the $20 cap with no change to any figure.
- **A-13 (M1.5):** the default input limit of 6,144 tokens limits a UI conversation to roughly 5-20 turns, depending on answer length (about 5 with 1,000-token answers, about 15 with 400-token answers). Invited users also have a 1,024-token output cap (admin 2,048), so long P1 answers often end with the FR-39 "cut off" note. Accepted by the human at Gate 1 as a known M1.5 limit. Any later context or slot tuning happens after deployment by configuration only (AD-9), with no code change; longer conversations otherwise wait for M2 memory. FR-42's "continue with recent turns only" option eases the limit without storing anything.

## 13. Open Questions

**Open.** (none)

**Closed at Gate 1 (PRD v5, M1.5).** OQ-11 to OQ-17 were answered by the human when approving v5 (2026-11-21) and folded into the approved text without a new version:

- **OQ-11 (closed): (a)** the key is kept in page memory only. -> FR-36.
- **OQ-12 (closed): (a)** no browser history. -> FR-41, section 5.
- **OQ-13 (closed): (b)** a safe markdown subset, raw HTML shown as text, no syntax highlighting. -> FR-44.
- **OQ-14 (closed): (a)** auto-retry only while readiness says the model is waking, then a manual Retry. -> FR-43.
- **OQ-15 (closed): (a)** the gateway serves the UI under one fixed path. -> FR-35, FR-52.
- **OQ-16 (closed): (c)** a clear "this conversation is too long, start a new chat" message, plus a one-click "continue with recent turns only" option that drops the oldest turns to fit and shows a visible note that earlier turns were left out; nothing stored. -> FR-42.
- **OQ-17 (closed): (a)** admin (P0) UI chats stay stored for 30 days under M1 retention, and the UI data notice says so. -> FR-46, section 9.

Other Gate 1 answers on v5 (closed):

- **Manual browser checklist:** run by the human at first deploy of M1.5 (like SM-8 and NFR-16); it does not block M1.5 Release-ready; agents write it and mark it as a human runbook step. -> FR-50.
- **Hebrew and right-to-left text:** Should, for Design; in only if low effort and low risk, otherwise the architect records why in the M1.5 ADR and skips it. -> FR-53.
- **Short conversations:** accepted as a known M1.5 limit; later tuning by configuration only. -> A-13.

**Closed.** OQ-1 to OQ-10 were answered by the human at Gate 1 round 1:

- **OQ-1 (closed):** Up to 10 known people, keys issued by hand; can grow to 50, or 100 at most, through configuration only; no public signup. -> FR-12, NFR-11, section 9.
- **OQ-2 (closed):** Two tiers by key: P0 admin (owner, all reference apps), P1 invited users. Room for a later open-link tier, out of scope for M1. -> FR-10, FR-19, section 9.
- **OQ-3 (closed):** Aging allowed within P1 only; nothing ever promoted to P0 or ahead of admin requests. -> FR-13, FR-14.
- **OQ-4 (closed):** Invited-key defaults 10 requests/min and 100k tokens/day; every limit configurable. -> FR-21.
- **OQ-5 (closed):** Admin always first; invited users on spare capacity, otherwise delayed within the queue-wait limit or rejected with retry-after; team proposes thresholds. Dollar cap, warn threshold and behavior-at-cap proposed by the architect in the hosting and cost ADR for Gate 2. -> FR-14, FR-15, FR-22, section 9.
- **OQ-6 (closed):** OpenAI-compatible chat-completions. -> FR-1 to FR-8.
- **OQ-7 (closed):** Streaming if the chosen engine provides it cheaply, otherwise deferred. -> FR-5.
- **OQ-8 (closed):** Per-tier retention in configuration: P0 content 30 days, P1 content never, metadata 30 days for all. -> FR-24, FR-25, SM-7.
- **OQ-9 (closed):** One general model. -> FR-6, section 4.
- **OQ-10 (closed):** Idle shutdown after N configurable minutes, cold starts accepted; always-on acceptable if cheap on the chosen platform. -> FR-27, NFR-6, NFR-7.

Hand-offs to the architect for Gate 2 (decided by the human there, not in this PRD): hosting providers, inference engine, the specific model and the external cap mechanism. Already settled at Gate 2 round 1 and folded into v3: monthly cap and overshoot, queue waits and depths (GQ-2), TLS without a domain (GQ-3), language and stack (GQ-5), streaming in M1 (GQ-6), tiers and retention (GQ-7), wake behavior (W4).

PRD change requests from Design:

- **CR-1 (FR-27, closed):** resolved by wake option W4 (always-on gateway, engine host woken on demand) without changing FR-27's intent; FR-27 reworded in v3. R-A-1 and R-A-2 no longer apply because the gateway stays up while the engine host is released.
- **CR-2 (NFR-3, NFR-4, closed):** closed by the budget raise (GQ-1, CR-2 answer c). The recommended option A meets NFR-3 and NFR-4 warm by estimate; unverified until measured at first deploy (A-10). No requirement changed.

Gate 2 round 2 decisions folded into v4 (closed):

- **GQ-9 (closed):** option (a), the gateway stays up at the cap and returns `budget_cap_reached`. -> FR-22, section 9 rule 3.
- **Budget email alerts (closed):** new requirement. -> FR-34.
- **GQ-11 (closed):** option A, P1 wake limits, admin exempt, all figures configurable. -> FR-21, section 9.
- **GQ-12 (closed):** option A, "not stored by the service" plus third-party GPU provider disclosure. -> section 2, section 4 item 5, US-10, FR-24, FR-32, section 9 data policy.

## 14. Review Log

| ID | Reviewer | PRD version | Comment (short) | Decision | Reason |
|---|---|---|---|---|---|
| R-A-1 | architect | v2 | FR-27 wake-on-request cannot be met on a plain VM without an always-on wake component; proposes operator wake by hand or schedule, connection errors while stopped, about 4 min cold start, in-memory queue lost at shutdown (change request CR-1). | Closed (v3) | Human chose W4 (Gate 2 round 1); the always-on gateway wakes the engine host, so FR-27's intent holds; reworded in v3 FR-27 and NFR-9. |
| R-A-2 | architect | v2 | FR-26 and FR-8 "model warming" error cannot be returned while the host is stopped. | Closed (v3) | Same root cause as R-A-1; with W4 the gateway is always up and returns the error. |
| R-A-3 | architect | v2 | Interpretations: per-key cost is an allocation when spend is driven by awake time (FR-22, FR-23); streaming together with a JSON schema is rejected in M1 (FR-3, FR-5). | Accepted | Both fit the PRD's intent (FR-3 forbids a success with invalid JSON; FR-5 is Should); recorded in the design, no PRD change. |
| R-A-4 | architect | v2 | HTTPS needs an operator-owned DNS name pointing at the host. | Closed (v3) | Superseded: the human approved TLS T1 (IP-address certificate, GQ-3), so no domain is needed; recorded as A-9. |
| R-A-5 | architect | v2 | Status header still said "Awaiting approval" after the human approved v2. | Accepted | Header set to Approved v2; administrative, no content change. |
| R-A-6 | architect | v5 | **Conflict (FR-9 vs FR-35, OQ-15 a):** a browser navigation cannot send a bearer token, so the page's static files must load without a key, but FR-9 requires a key on every endpoint except liveness and readiness. Fix: in FR-35 (leaving FR-9 text unchanged), state that the UI's static files are public, hold no data or secret, and FR-9 still applies to every API route. | Accepted | FR-35 now makes static UI files public (no data or secret); FR-9 text unchanged and still covers every API route. |
| R-A-7 | architect | v5 | **OQ-15 feasible at no cost:** (a) same origin needs no new dependency, host, process or port: Starlette (already a dependency) serves fixed files from the gateway process on the existing uvicorn TLS listener and IP certificate, with no CORS. Constraint: serve under a fixed path (for example `/chat`), not a catch-all at `/`, or unknown routes lose the JSON 404 shape and an M1 test assertion breaks (FR-52). (b) adds CORS settings and a second origin holding the key. Fix: OQ-15 (a) says "under a fixed path"; recommendation (a) agreed. | Accepted | OQ-15 (a) now says "under one fixed path, not a catch-all"; FR-52 keeps the M1 JSON 404; recommendation (a) kept. |
| R-A-8 | architect | v5 | **A-11 and the address (FR-35):** browsers should accept the IP-address certificate (checked at deploy, as A-11 says). But HSTS is ignored for IP hosts, and port 80 is closed except during certbot's few seconds, so `http://<ip>` fails with no redirect; a redirect would need a listener on 80 that clashes with the certbot one-shot (NFR-9). Fix: FR-35/FR-51 say the documented address is the full `https://<gateway-ip>/<path>` URL and there is no HTTP redirect in M1.5. | Accepted | FR-35 and FR-51 give the full https URL and state no HTTP redirect in M1.5. |
| R-A-9 | architect | v5 | **NFR-20 vs the existing gateway:** the gateway sends no security headers today; adding them to every response would change M1 API responses (FR-52). Fix: NFR-20 applies to the UI's responses only, with CSP `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, plus `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`. `connect-src 'self'` also enforces FR-36 (key never sent elsewhere) and FR-45. Feasible in about 15 lines. | Accepted | NFR-20 scoped to UI responses only (FR-52 says so); the policy properties are listed, exact values left to the design. |
| R-A-10 | architect | v5 | **NFR-15 feasible with wide margin:** about 30-60 KB is expected for plain ES modules, one CSS file and a hand-written safe markdown subset, with no build step. Fix (optional, D3): lower the proposed value to 100 KB. That limit alone keeps out a framework plus a markdown library and a build toolchain. Otherwise keep 250 KB. | Accepted | NFR-15 lowered to 100 KB; fits the expected 30-60 KB and keeps out frameworks and build toolchains (D3). |
| R-A-11 | architect | v5 | **Stop vs FR-16 (FR-40, SM-10):** feasible. On disconnect the gateway already removes a queued request or frees the slot, settles quota to the tokens streamed, and stores no P0 content for a stopped or failed turn (only completed ones). SM-10 can be measured locally against a real uvicorn process with the mock engine. Deployed, the GPU-side stop goes through the RunPod proxy and is best effort ("wherever the engine allows"). Fix: keep SM-10 local only; FR-46's notice says "completed admin answers are stored for 30 days". | Accepted | SM-10 stays local (now against a real local server); FR-40 notes GPU-side stop is best effort; FR-46 notice says completed admin answers are stored. |
| R-A-12 | architect | v5 | **Auto-retry can spend a second P1 wake (FR-43, OQ-14 a, FR-21):** if a wake fails or times out, the engine goes back to asleep, and once the failed-wake pause ends (AD-21) the next automatic retry starts a new wake that counts against the key's 2 a day. Fix: FR-43 says automatic retry runs only while readiness reports `waking`; if it reports `asleep` after a wake was seen, retrying stops and a manual Retry is offered. Readiness is polled only while a request is waiting, not continuously. | Accepted | FR-43 and OQ-14 (a): auto-retry only while readiness says waking, then manual Retry; readiness polled only while waiting. |
| R-A-13 | architect | v5 | **Tier is not known early (FR-46, FR-43):** a streamed response sends its headers with the first token (the gateway waits for the first output so early failures stay proper HTTP errors). During a P0 cold start (up to 300 s) there are no headers yet, and `GET /v1/models` carries no `x-lls-tier`. Fix options: (a) show a notice for both tiers until the first answer, then the tier notice; (b) add `x-lls-tier` to `/v1/models` responses, an additive header that FR-52 would have to allow explicitly. Recommend (b), about 2 lines. | Accepted | Option (b): FR-46 takes the tier from `x-lls-tier` on `GET /v1/models`; FR-52 and section 4 allow this one additive header. |
| R-A-14 | architect | v5 | **Error details (FR-42):** a mid-stream failure arrives as an `error` SSE frame followed by `[DONE]`. `request_too_large` covers both body size and the input-token limit (`param: messages`). While the engine is asleep, input is counted with a conservative estimate, so a conversation near the limit can be refused while asleep and accepted once warm. Fix: FR-42 notes that the "too long" message follows the server's check and may be conservative near the limit. No other change. | Accepted | FR-42 notes the "too long" message follows the server check and may be conservative near the limit. |
| R-A-15 | architect | v5 | **A-13 turn estimate is optimistic:** with the 6,144-token input limit and output caps of 2,048 (P0) and 1,024 (P1) tokens (AD-9), a chat lasts about 5 turns with 1,000-token answers and about 15 with 400-token answers. P1 answers over 1,024 tokens often end with the FR-39 "cut off" note. Fix: A-13 says "about 5-20 turns" and mentions the P1 output cap. NFR-17's 50-turn case is a test shape with short turns, which is fine. | Accepted | A-13 now says about 5-20 turns and mentions the 1,024-token P1 output cap. |
| R-A-16 | architect | v5 | **Browser test tooling (FR-50, D3/D10), COSTLY as browser automation:** Playwright or Selenium needs browser binaries (about 100-300 MB per engine) that are not in the D10 pre-approvals, and testing WebKit and Firefox costs more. Lean path: Node, already on this Mac, with its built-in `node --test` and no npm packages, tests the UI's logic modules (SSE parsing, error mapping, conversation list, markdown escaping, retry rule), run from pytest so the existing gate covers it. pytest covers headers, asset size, an external-URL scan, Stop over real uvicorn and the data-store check. DOM, keyboard, accessibility and NFR-18 browsers go on the manual checklist. Fix: FR-50 allows "a JavaScript runtime already on the Mac, with no packages" and names NFR-18, NFR-19 and DOM behaviors as checklist items. Playwright only with a D10 approval. | Accepted | FR-50 allows the built-in JS test runner with no packages plus Python tests; DOM, NFR-18, NFR-19 on the manual checklist; Playwright only with D10 approval (no OQ needed). |
| R-A-17 | architect | v5 | **SM-9 cannot be observed in an automated run without a browser.** Fix: the automated part of SM-9 is the CSP `connect-src 'self'` header test plus a static scan of the UI assets for absolute URLs. The browser network-panel check goes on the manual checklist. | Accepted | SM-9 split into automated (policy header, URL scan, store check) and manual (network panel). |
| R-A-18 | architect | v5 | **OQ-17 impact:** (a) needs nothing. (b) adds a per-request field or header (a new API surface any P0 client could use) and changes FR-24, which conflicts with FR-52. (c) adds a per-key `content_days` override: one key-table migration and an `lls keys set` flag (about 30 lines plus tests), with FR-10/FR-24 rewording and an ADR-0007 amendment. It must be reduce-only (never above the tier; P1 stays 0). Neither blocks M2. Note: P0 chats store the whole conversation on each turn (up to about 25 KB a turn), which is negligible, and FR-25 purge by time range covers it. Fix: keep recommendation (a); if not (a), prefer (c) and state reduce-only. | Accepted | OQ-17 options carry the impact notes; recommendation (a), else (c) reduce-only. |
| R-A-19 | architect | v5 | **Mobile details (FR-38, FR-49; nit):** Enter-to-send is awkward on touch keyboards, and iOS Safari does not reliably fire the leave-page prompt. Fix: FR-38 makes Enter send on desktop, while on touch devices only the Send button sends; FR-49 is best effort on iOS. | Accepted | FR-38: Enter sends on desktop only; FR-49 best effort on iOS Safari. |
| R-A-20 | architect | v5 | **Gate false positive (FR-50, info, no PRD change):** the quality gate's secret-scan pattern (`api[_-]?key`, `token`, `passw(or)?d` followed by `:` or `=`) matches ordinary UI code such as `apiKey = ...`. The design will use names that avoid the pattern, without weakening the scan. Recorded so it is not mistaken for a leak. | Accepted | Information only, no PRD change; the design avoids names that trip the secret scan without weakening it. |
| R-H-1 | human (Gate 1) | v5 | Approved v5 with answers to OQ-11 to OQ-17, the FR-50 manual checklist timing, Hebrew/RTL (Should) and A-13. | Accepted | Header set to Approved v5; answers folded in and OQ-11 to OQ-17 closed without a new version, as the human instructed. |

## 15. Disputed - for Human Decision

(none)

## 16. Changelog

### Errata (no scope change, no version bump)

- **E-1 (FR-33, 2026-11-21, Release-ready):** in M1 a client `session_id` (or `user`) is accepted, validated (1 to 64 characters of `[A-Za-z0-9_-]`) and passed to the scheduler, but it is not stored in request metadata. It has no effect on generation. Reason: storing it would add a client-supplied value to the metadata store for no M1 use (security SM-7 review). This records shipped behavior under assumed option (a) during the unattended run (O3); FR-33's intent (reserved and accepted for M2) is unchanged. Storing it per request row stays an M2 extension point (design.md section 12). Flagged for human review; if the human wants it stored in M1, that is a v5 change.

- **E-2 (FR-46, section 9, 2026-11-21, M1.5 Design, clarification inside Approved v5):** the admin (P0) UI notice names messages and answers as stored and shows the configured P0 content-retention days supplied by the server, not a fixed 30 days. Source: human's Gate 1 answer OQ-17 (a) and its security-review condition R-S-1/R-S-2 (design.md 15.10, AD-70). Wording only; no scope, behavior or default change.

- **E-3 (FR-46, section 9, 2026-11-21, M1.5, clarification inside Approved v5):** the admin (P0) UI notice no longer says "stopped or failed turns are not stored". Clarified wording (as shipped in `errors.mjs`): "Your messages and answers are stored by the service. Answers the service finished are stored for N days (N = the configured P0 retention days), even if the connection dropped, and an automatic retry may store a second copy." Reason: if the browser connection drops after the server finished generating, the answer is stored although the page shows nothing, and the automatic retry can store a second copy (threat-model R43, D-U6-1). Wording only; storage behavior, the 30-day default and every other FR-46 sentence are unchanged. FR-46's body text above keeps its original phrase; this erratum governs.

- **v5 approval - 2026-11-21 -** The human approved v5 at Gate 1 and told the PM to fold in the answers without opening a new version. Header set to `Approved v5`. Changes, each from the human's "PRD v5 answers (Gate 1, 2026-11-21)":
  1. FR-35, FR-52: UI served by the gateway under one fixed path (OQ-15 a).
  2. FR-36: key kept in page memory only (OQ-11 a).
  3. FR-41 and section 5: no browser history (OQ-12 a).
  4. FR-42: "too long" message plus a one-click "continue with recent turns only" option with a visible note; nothing stored (OQ-16 c).
  5. FR-43: auto-retry while readiness says waking, then manual Retry (OQ-14 a).
  6. FR-44: safe markdown subset, raw HTML as text, no syntax highlighting (OQ-13 b).
  7. FR-46: admin UI chats stay under M1 retention, notice says so (OQ-17 a).
  8. FR-50: the manual browser checklist is a human runbook step run at first deploy; it does not block M1.5 Release-ready.
  9. New FR-53 (Should): Hebrew and mixed Hebrew/English text, only if low effort and low risk, else recorded in the M1.5 ADR and skipped. Section 4 item 5 and section 11 now say FR-35 to FR-53.
  10. A-13: accepted as a known limit; later tuning by configuration only.
  11. Section 13: OQ-11 to OQ-17 closed. Section 14: R-H-1 added. Every M1 requirement is unchanged.
- **v5 - 2026-11-21 -** v4 plus the M1.5 scope (web chat UI), following the human's "M1.5 definition (2026-11-21)" answer and override O5. Status `Awaiting approval` (Gate 1). Review: one architect round (round 1, the only round planned by O5) on v5, closed in cycle 35; comments R-A-6 to R-A-20 all accepted and applied in v5 before submission; no disputes. The security-engineer reviews at the start of Design. Every M1 requirement (FR-1 to FR-34, NFR-1 to NFR-13, SM-1 to SM-7, A-1 to A-10) is unchanged, and erratum E-1 stays. Changes:
  1. Header: v5, Draft.
  2. Section 1: two sentences added describing M1.5.
  3. Section 2: new "Chat user (M1.5)" persona row.
  4. Section 3: new 3.5, the web chat UI workload (first-party client, not a reference repo).
  5. Section 4: new "M1.5 scope" subsection. The M1 list is unchanged.
  6. Section 5: removed "A chat web UI or end-user front end" (per the answer). Added the M1.5 non-goals (no history or memory, no accounts, no admin console, no tools or uploads, no JSON mode, model picker or sampling controls, no native app, no new host or service or third-party assets).
  7. Section 6: new US-13 to US-17.
  8. Section 7: new group "Web chat UI (M1.5)", FR-35 to FR-52.
  9. Section 8: new NFR-14 to NFR-20. NFR-1 to NFR-13 are stated to still hold.
  10. Section 9: new "Web chat UI (M1.5)" paragraph. The policy is unchanged and the UI is an ordinary client of a key.
  11. Section 10: new SM-8 to SM-10.
  12. Section 11: the M1 summary now points to the section 4 M1 list and FR-1 to FR-34, and M1 is marked delivered. New "M1.5 - Web chat UI" subsection with what it must avoid blocking for M2. M2+ gains the chat UI history and memory item.
  13. Section 12: new A-11 to A-13.
  14. Section 13: new Gate 1 questions OQ-11 to OQ-17. The closed list is kept.
  15. Architect review round 1 (R-A-6 to R-A-20, all accepted), applied before Gate 1. Header set to `Awaiting approval`. FR-35: full `https://<gateway-ip>/<path>` address, no HTTP redirect, public static files as an exception to FR-9 (FR-9 text unchanged). FR-38: Enter sends on desktop only. FR-40: GPU-side stop best effort when deployed. FR-42: "too long" may be conservative near the limit. FR-43: auto-retry only while readiness says waking, readiness polled only while waiting. FR-46: tier from `x-lls-tier` on `GET /v1/models`; notice says completed admin answers are stored. FR-49: best effort on iOS Safari. FR-50: built-in JS test runner with no packages plus Python tests, manual checklist for browser-only checks, browser automation only with D10 approval. FR-51: full URL and the new header documented. FR-52: fixed UI path, the one allowed additive header, security headers on UI responses only. NFR-15: 250 KB lowered to 100 KB. NFR-20: scoped to UI responses, policy properties listed. SM-9: split into automated and manual parts. SM-10: against a real local server process. A-13: about 5-20 turns plus the P1 output cap. Section 4 M1.5 item 5: notes the one additive header. OQ-14 (a), OQ-15 (a) and OQ-17 options updated with the architect's notes. No M1 requirement changed.
- **v4 - 2026-11-20 -** v3 plus exactly the four changes the human pre-approved in "Gate 2 answers, round 2 - PRD v4 pre-approval"; status set to Approved v4 per that answer ("PRD v4 approved"). No review round (pre-approved). No other scope change. Changes:
  1. GQ-9 option a: at 100% the gateway stays up and refuses all new generation (P0 and P1) with `budget_cap_reached` and retry-after at the next month; running requests finish within `REQUEST_TIMEOUT_S`; cap state persisted; GPU pod terminated. Resolves v3's pending item. Sections: FR-22, section 9 rule 3, section 13.
  2. Budget email alerts: new FR-34 (email at 70/85/100% stages, once per stage per month, settings from env vars in `.env.example`, off when recipient empty and in tests, failures logged and retried, never affect requests or the cap). Numbered FR-34 to avoid renumbering.
  3. GQ-11 option A: P1 wake limits (2 wakes per key per day, about 2 h P1 awake allowance per day, then `rate_limit_exceeded` and no idle-timer extension), admin exempt, wakes audit-logged, GPU-seconds per key, all figures configurable. Sections: FR-21, section 9 (new "Wake limits" paragraph).
  4. GQ-12 option A: invited-user promise worded "not stored by the service", onboarding discloses third-party GPU processing. Sections: section 2 (invited user row), section 4 item 5, US-10, FR-24, FR-32, section 9 data policy.

- **v3 - 2026-11-20 -** Post-approval revision from the human's Gate 2 answers round 1 and the architect's PRD v3 request (design.md section 10). Needs Gate 1 approval again (D4). Zero review rounds before submission; reviewers may get 1 round on the changed sections. Everything else is v2's approved text. Changes, each with its trigger:
  1. NFR-9: one host replaced by an always-on gateway host (service and store) plus an on-demand engine host (engine only), one long-running process or container each plus a one-shot certificate job; the gateway is the wake component. Trigger: CR-1 answer, W4 preferred.
  2. FR-27: engine host released after N idle minutes (default 15) while the gateway stays up; requests during wake queue or get model-warming; new maximum awake time (default 8 h). Trigger: CR-1 answer (W4) and GQ-1 follow-up (GPU that stops when idle).
  3. FR-31, section 4 item 8, and the matching wording in section 1 and the section 11 M1 summary: two hosts at up to two providers. Trigger: W4 and GQ-1 (explore several providers).
  4. A-4: split setup (one GPU engine host behind one always-on gateway). Trigger: W4.
  5. NFR-6 cold-start limit 5 min; NFR-7 idle cost at or below $2/month. Trigger: GQ-1 (stop-on-idle GPU) with values from the proposed ADR-0001/0004.
  6. US-3, FR-22 and section 9 cost rules: external pre-set cap of $20/month (ceiling $50, up to 10% overshoot accepted); service meter as second layer (warn 70%, P1 cutoff 85%); A1 at the cap with the engine host released; whether the gateway stays up at the cap is pending GQ-9. Trigger: GQ-4 answer and cap-precision follow-up; earlier A1 answer.
  7. NFR-8: reworded around the external cap. Trigger: GQ-4.
  8. FR-15: approved queue defaults recorded (P0 wait 300 s, depth 20; P1 wait 120 s, depth 10; 4 slots with P1 at most 3 on the GPU host, slot count confirmed at Gate 2). Trigger: GQ-2 approval and slot revision for the new host.
  9. A-9 added: no domain needed (IP-address certificate); R-A-4 closed. Trigger: GQ-3 approval and domain-check deferral.
  10. A-10 added and section 13 updated: CR-2 closed by the budget raise (option A meets NFR-3/NFR-4 warm, estimate, unverified until measured); CR-1 closed by W4 (R-A-1, R-A-2 closed). Trigger: CR-2 answer (c) and W4.
  11. A-5 and section 13 hand-offs updated to list what Gate 2 round 1 already settled. Administrative.

- **v2 - 2026-11-20 -** Folds in the human's Gate 1 round 1 answers (v1 not approved) and closes OQ-1 to OQ-10. Changes: invited users capped at 10 by configuration, raisable to 100 (FR-12, NFR-11). Tiers reduced to two, fixed by key: P0 admin and P1 invited; P2 batch and per-request tier choice removed; reserved room for a later open-link tier (FR-10, FR-19). Starvation rule: aging and fairness within P1 only, nothing ahead of P0 (FR-13, FR-14). Invited-key quota defaults set (FR-21). P1 served on spare capacity, otherwise delayed or rejected with retry-after, with proposed queue thresholds (FR-15). Budget values and behavior-at-cap handed to the architect's hosting and cost ADR (FR-22, section 9). API fixed to OpenAI-compatible chat-completions (FR-1 to FR-8). Streaming conditional on the engine (FR-5). Per-tier retention added (FR-24, FR-25, SM-7). One general model. Idle shutdown with cold starts added (FR-27, NFR-6). EnglishUnseenTutorAgent moved to P0 since all reference apps use admin keys. Requirements renumbered (FR-1 to FR-33, NFR-1 to NFR-13). No review round on v2 before the gate, per the human's instruction.
- **v1 - 2026-11-20 -** First draft. Defines the M1 scope (authenticated serving of open-weight models, priority queue, quotas, cost guard, mock engine, runbook and docs) and the M2+ direction. Workloads are summarized from the three reference use cases. Product-level open questions OQ-1 to OQ-10 are proposed.

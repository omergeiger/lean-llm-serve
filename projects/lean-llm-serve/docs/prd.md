# lean-llm-serve - Product Requirements

| Version | Status | Date |
|---|---|---|
| v4 | Approved v4 | 2026-11-20 |

## 1. Objective

The owner runs several personal LLM applications that all call a closed, hosted model API today. They want a small service, under their own control, that serves one open-weight LLM over HTTP from a small always-on gateway and a GPU engine host woken on demand. The owner (admin) is the main user. Up to 10 invited people can also get access, and a two-tier priority queue makes sure admin requests always run first. The outcome for M1 is a service with few moving parts and a predictable bill. It authenticates every caller, speaks the OpenAI-compatible chat-completions API, orders requests by tier, enforces usage and cost limits, and returns reliable structured (JSON) output. That is enough for the three reference applications to run on it unchanged in shape. M2+ builds agentic application support on top of the same service. M1 must leave room for M2 without building any of it.

## 2. Target Users and Personas

| Persona | Who | What they need |
|---|---|---|
| **Admin (owner)** | The person who funds and runs the service and builds the reference apps. All reference apps use admin keys. | Their requests always run first. Structured JSON output they can rely on. A hard cap on spend. A simple way to add, change and revoke invited users. Visibility into usage and cost. Prompt and completion content kept 30 days for debugging. |
| **Admin as operator** | The same person doing operations. | Deploy and tear down from one runbook. Set the model, limits, retention and keys through configuration, with no code changes. A health and readiness view. Idle cost kept low (idle shutdown). |
| **Invited user** | Up to 10 people the admin knows personally, each with a hand-issued key. Can grow to 50, or 100 at most, through configuration only. | A documented OpenAI-compatible API with an API key. Served when there is spare capacity. Clear errors when they are rate-limited, over quota or the queue is busy, with a hint about when to retry. Fair treatment among invited users. Their prompts and completions are not stored by the service, and they are told up front that prompts are processed by a third-party GPU provider. |
| **App developer** | The admin, wiring a reference app to the service. | An API shape stock client libraries already speak, so moving an app to the service is mostly a change of base URL, key and model name. |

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

## 5. Non-Goals

- Proxying, or falling back to, any closed-model API.
- Tool calls, web search, MCP, memory, sessions held on the server, agent loops or multi-agent orchestration (M2+).
- A third tier for open-link users, public signup or self-service key issuance.
- Serving more than one model at a time, or swapping models on demand.
- Training, fine-tuning or hosting adapters for users.
- Embeddings, image, audio or other non-text modalities.
- Any API shape other than OpenAI-compatible chat-completions and model listing (for example legacy text completions or the Anthropic Messages shape).
- High availability, multiple regions, autoscaling across several GPU hosts, Kubernetes, service mesh or managed ML platforms.
- A chat web UI or end-user front end.
- Billing or payments for invited users.
- Any change to the three reference repositories.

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

## 10. Success Metrics

- **SM-1:** For each reference use case, a replay harness in this repository (not in the reference repos) sends requests shaped like that app's real requests against the deployed service. 100% of schema-constrained responses are valid against their schema across 50 runs per shape.
- **SM-2:** TextAuditAI-shaped requests finish in 60 s or less in at least 95% of 50 runs on the deployed, warm service. At least 80% of the edits returned pass the app's own edit-validation rules (exact quote, unique and non-overlapping). This is measured by reimplementing those rules from the documented contract, not by running the app.
- **SM-3:** In the local priority load test (NFR-2), P0 ordering is correct in 100% of trials, no P1 request ever starts ahead of a queued P0 request, and no request is lost.
- **SM-4:** Actual spend in the first full month of use is at or below the approved hard cap, and idle cost is at or below the target in NFR-7.
- **SM-5:** The admin can onboard an invited user (create key, set quota, hand over docs) in 10 minutes or less without a redeploy, and can revoke them in 1 minute or less.
- **SM-6:** A first deploy from the runbook by the admin takes 60 minutes or less of hands-on time, and teardown leaves no billed resources behind.
- **SM-7:** In a retention test, no P1 prompt or completion text is found in any log or store, and P0 content and all metadata older than the configured period are gone.

## 11. Roadmap

### M1 - LLM serving (in scope for this PRD)

Everything in sections 4 and 7: OpenAI-compatible chat-completions serving of one open-weight model with schema-constrained JSON, a two-tier priority queue (admin first, invited users on spare capacity), hand-issued keys with quotas, per-tier retention, an external spend cap with an in-service meter, idle shutdown of the engine host, usage reporting, a mock engine, packaging and a runbook for the gateway and engine hosts, and docs. Built only after this PRD is approved (Gate 1) and the design is approved (Gate 2).

### M2+ - Agentic application support (direction, not requirements)

This list is direction only. None of it is built until the human approves an M2 PRD revision.

- **Memory management:** conversation and session state held on the server, summarization or windowing for long contexts, and possibly per-user long-term memory (which may need embeddings).
- **Tool calls:** model-issued tool calls with a runtime that executes them: web search, local tools, and connections to MCP servers. Includes the sandboxing and permission model for tools.
- **Multi-turn agent loops:** the service drives plan, act and observe cycles for a client, with step limits and budgets per loop.
- **Multi-agent setups:** several agent roles that share or pass context. Covers patterns like DebatingAgents' moderator and speakers, run on the server side.
- **First target:** an agentic, multi-turn version of TextAuditAI. For example, iterating on a rewrite across turns while keeping the user's accepted and rejected edits as memory, and optionally checking facts or style references through tools.
- **Also unblocked by M2:** DebatingAgents' web-search persona builder.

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

## 13. Open Questions

No product-level questions are open. OQ-1 to OQ-10 were answered by the human at Gate 1 round 1 and are closed:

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

## 15. Disputed - for Human Decision

(none)

## 16. Changelog

### Errata (no scope change, no version bump)

- **E-1 (FR-33, 2026-11-21, Release-ready):** in M1 a client `session_id` (or `user`) is accepted, validated (1 to 64 characters of `[A-Za-z0-9_-]`) and passed to the scheduler, but it is not stored in request metadata. It has no effect on generation. Reason: storing it would add a client-supplied value to the metadata store for no M1 use (security SM-7 review). This records shipped behavior under assumed option (a) during the unattended run (O3); FR-33's intent (reserved and accepted for M2) is unchanged. Storing it per request row stays an M2 extension point (design.md section 12). Flagged for human review; if the human wants it stored in M1, that is a v5 change.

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

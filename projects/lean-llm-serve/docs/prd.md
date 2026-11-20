# lean-llm-serve - Product Requirements

| Version | Status | Date |
|---|---|---|
| v1 | Awaiting approval | 2026-11-20 |

## 1. Objective

The owner runs several personal LLM applications that all call a closed, hosted model API today. They want a small service, under their own control, that serves open-weight LLMs over HTTP from a single cloud host. The owner is the main user. A few outside users can also get access, and a priority queue makes sure the owner's interactive work runs first. The outcome for M1 is a service with few moving parts and a predictable bill. It authenticates every caller, orders requests by priority tier, enforces usage and cost limits, and returns reliable structured (JSON) output. That is enough for the three reference applications to run on it unchanged in shape. M2+ builds agentic application support on top of the same service. M1 must leave room for M2 without building any of it.

## 2. Target Users and Personas

| Persona | Who | What they need |
|---|---|---|
| **Owner** | The person who funds and runs the service. Builds the reference apps. | Their interactive requests run first. Structured JSON output they can rely on. A hard cap on spend. A simple way to add, change and revoke outside users. Visibility into usage and cost. |
| **Owner as operator** | The same person doing operations. | Deploy and tear down from one runbook. Set the model, limits and keys through configuration, with no code changes. A health and readiness view. Idle cost kept low. |
| **Outside user** | A small number of people the owner invites (who exactly is OQ-1). | A documented API with an API key. Clear errors when they are rate-limited, over quota or deprioritized, with a hint about when to retry. Fair treatment within their tier. Their prompts are not kept longer than necessary (OQ-8). |
| **App developer** | The owner, wiring a reference app to the service. | An API shape that existing client libraries already speak (OQ-6), so moving an app to the service is mostly a change of base URL, key and model name. |

## 3. Reference Use Cases

All three apps call a closed hosted model today. This section describes their workloads so M1 can serve them. **No changes to those repositories are planned here.** Moving an app to this service is the owner's separate decision and separate work.

### 3.1 DebatingAgents

- **What it is:** a local single-page app that simulates a moderated debate between 2-5 user-defined personas. The user moves the debate forward one turn per button press and can edit a turn before committing it.
- **Request pattern:** short multi-turn. Each "next turn" makes 1-2 sequential calls: an optional moderator decision (short, about 256 output tokens max, JSON with the next speaker and a framing note), then the speaker's turn (system prompt is the persona, one user message holds the whole transcript, up to about 1,500 output tokens). The prompt grows with the transcript. An optional persona builder makes a web-search research call, then a structured-output synthesis call.
- **Latency tolerance:** low. A person waits on every turn and the button is disabled until it finishes. Seconds matter. A moderator decision should feel near-instant, and a speaker turn should start appearing or finish within tens of seconds.
- **Output format needs:** plain text for turns. JSON matching a schema for moderator decisions and persona synthesis. It sends no sampling parameters (no temperature or top-p).
- **Expected volume:** one user, short sessions. Roughly 10-40 calls per session and a few sessions per week. Bursty: one request at a time, back to back.
- **Proposed priority tier:** P0 (owner interactive).
- **Needs on an open-weight backend:** a chat-style endpoint with system and user messages and a max-tokens limit. Schema-constrained JSON output. Prompts of several thousand tokens (the transcript grows each turn). The web-search persona builder needs server-side tools. That is out of scope for M1 (see M2+), so in M1 that one feature would need search done outside the service or would be unavailable. Today it calls the hosted API through a small dev-server proxy that holds the key. The proxy would point at this service instead.

### 3.2 TextAuditAI

- **What it is:** a single-page writing assistant. The user submits a message (up to 5,000 characters) and free-text tone and content requirements (up to 1,000 characters). They get back a list of small, non-overlapping edits (replace, insert, delete), each with a category and a one-line justification. They then accept or reject each edit.
- **Request pattern:** one call per "generate" click. Single turn, no streaming. The backend validates the returned edit list before the UI sees it. Today the call goes through a headless CLI with a JSON schema and every tool disabled.
- **Latency tolerance:** medium. A person waits behind a spinner, and the app gives up at 60 seconds. The whole request, including queue wait, must finish well under 60 seconds.
- **Output format needs:** strict JSON matching an edit schema. Edits quote text from the input exactly, so the model must follow instructions precisely. Invalid JSON is a hard failure.
- **Expected volume:** one user, roughly 5-50 calls per day. Input about 1,000-1,600 tokens (message, context and instructions). Output a few hundred to about 1,500 tokens.
- **Proposed priority tier:** P0 (owner interactive).
- **Needs on an open-weight backend:** an HTTP call in place of the CLI. Schema-constrained JSON output. A model good enough to quote spans exactly and keep edits from overlapping (the app already drops bad edits, so occasional misses are tolerable). End-to-end latency under 60 s at P0.
- **M2 relevance:** an agentic, multi-turn version of TextAuditAI is the first M2 target (see section 11).

### 3.3 EnglishUnseenTutorAgent

- **What it is:** an adaptive English-reading tutor for students in grades 1-12, built as a graph workflow. Each session round pre-teaches vocabulary, generates a reading passage at the student's level and asks four questions. It then grades the answers with partial credit, gives feedback and adapts the difficulty. The student profile is kept in a local database.
- **Request pattern:** several sequential model calls per round: vocabulary, passage, questions, then grading. A session has 1-3 rounds by default, so about 5-20 calls per session. Calls are chained, and each depends on the one before. The student waits between steps.
- **Latency tolerance:** medium. A student waits for the passage and the feedback, so up to about 10-30 seconds per step is acceptable. It is not batch work, but a few seconds of queue wait is fine.
- **Output format needs:** JSON for vocabulary lists, questions and grading results. Today these come from prompt instructions and are parsed after the fact (not schema-enforced), so schema-constrained output would make them more reliable. Plain text for passages. It uses two sampling temperatures (higher for creative content, lower for grading), so the API must accept a temperature.
- **Expected volume:** low today, a few sessions per day at most. If students use it directly, several sessions could run at once.
- **Proposed priority tier:** P1 (standard interactive), because it tolerates a little queue wait and should not delay the owner's P0 work. The owner may choose P0 instead.
- **Needs on an open-weight backend:** an endpoint its existing framework can talk to through a stock client library (the code would switch to an open-API-compatible chat client). Temperature control. JSON output. Passages of up to about 400 words at a controlled reading level. Output of about 600 tokens per call is enough.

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

## 4. Scope (M1)

M1 is LLM serving only:

1. An authenticated HTTP API for chat-style text generation from one or more open-weight models (how many is OQ-9). Schema-constrained JSON output is supported, and streaming depends on OQ-7.
2. A priority queue that runs requests in order of their priority tier.
3. Per-user identity through API keys, with each key mapped to a tier and quotas.
4. Usage tracking, per-user quotas and a global cost guard enforced as product rules.
5. A mock engine so everything runs and is tested on a GPU-less Mac.
6. Packaging and a runbook the human uses to deploy to one cloud host (agents never deploy).
7. Docs: API reference, operator guide and onboarding guide for outside users.
8. M2 extension points: the API reserves fields for tools and sessions, and refuses them clearly in M1.

## 5. Non-Goals

- Proxying, or falling back to, any closed-model API.
- Tool calls, web search, MCP, memory, sessions held on the server, agent loops or multi-agent orchestration (M2+).
- Training, fine-tuning or hosting adapters for users.
- Embeddings, image, audio or other non-text modalities.
- High availability, multiple regions, autoscaling across several GPU hosts, Kubernetes, service mesh or managed ML platforms.
- A chat web UI or end-user front end.
- Billing, payments or self-service signup for outside users.
- Any change to the three reference repositories.

## 6. User Stories

- **US-1:** As the owner, I want my interactive requests to run before anyone else's queued requests so that my apps feel responsive even when outside users are active.
- **US-2:** As the owner, I want to ask for JSON that matches a schema and get either valid JSON or a clear error so that my apps never parse broken output as a success.
- **US-3:** As the owner, I want a hard monthly spend limit that the service enforces so that a runaway client or outside user cannot surprise me with a bill.
- **US-4:** As the operator, I want to add, change the tier of and revoke an outside user's key without redeploying so that sharing access is cheap and reversible.
- **US-5:** As the operator, I want per-user usage (requests, tokens, compute time, queue wait) so that I can see who uses what and tune limits.
- **US-6:** As the operator, I want to deploy and tear down the service from one runbook so that hosting stays a short, repeatable human step.
- **US-7:** As an outside user, I want clear errors with a retry hint when I am over quota or the queue is full so that my client can back off correctly.
- **US-8:** As the app developer, I want an API my existing client libraries already speak so that moving an app over is mostly a configuration change.
- **US-9:** As the app developer, I want to send a lower priority on a request than my key's default so that background or bulk jobs do not compete with my interactive work.
- **US-10:** As a contributor, I want the whole service to run and pass its tests on a GPU-less laptop with a mock engine so that development needs no cloud resources.

## 7. Functional Requirements

Priority: **Must** = needed for M1 acceptance; **Should** = in M1 unless the design shows it costs too much (decided at Gate 2).

**Generation API**

- **FR-1 (Must):** The service exposes a chat-style generation endpoint. It accepts an ordered list of messages with roles system, user and assistant, a model identifier and a max output tokens value, and returns the generated text, the stop reason and input and output token counts. *Serves: all.*
- **FR-2 (Must):** The generation endpoint accepts optional `temperature` and `top_p`. When they are left out, the model's configured defaults apply. *Serves: Tutor; DebatingAgents relies on the defaults.*
- **FR-3 (Must):** A request can include a JSON schema. The successful response is then JSON that parses and validates against that schema. If the service cannot produce valid output, it returns an explicit error and never a success containing invalid JSON. *Serves: all; critical for TextAuditAI.*
- **FR-4 (Must):** The API follows the compatibility choice in OQ-6. A reference-app-shaped request built with a stock client library for that API succeeds by changing only the base URL, API key and model name. *Serves: all.*
- **FR-5 (Should, depends on OQ-7):** A request can ask for a streamed response. Tokens are delivered as they are generated, and the final event carries the token usage. *Serves: DebatingAgents, outside users.*
- **FR-6 (Must):** A model-listing endpoint returns the models the service currently serves and each model's maximum context length. *Serves: all.*
- **FR-7 (Must):** Each request is checked against configurable limits for input tokens and output tokens (overall and per tier). A request over a limit is rejected before it is queued, with a 4xx error naming the limit. *Serves: all; cost control.*
- **FR-8 (Must):** Every error response uses one documented JSON shape with a stable machine-readable code and a human-readable message. At minimum there are distinct codes for: unauthenticated, forbidden, invalid request, unsupported feature, quota exceeded, queue full, queue wait timeout, model warming or unavailable, generation timeout, structured output failure, budget cap reached and internal error. Rate-limit, quota and queue errors include a retry-after hint. *Serves: all.*

**Access**

- **FR-9 (Must):** Every endpoint except liveness and readiness requires an API key sent in a request header. A missing or invalid key returns 401. Keys never appear in URLs or logs. *Serves: all.*
- **FR-10 (Must):** Each key maps to a user identity, a default priority tier, a maximum allowed tier and quota settings. *Serves: all.*
- **FR-11 (Must):** The operator can create, list, change the tier or quotas of, and revoke keys without a redeploy or code change. A revoked key is refused within 60 seconds. A newly created key's secret value is shown to the operator once. *Serves: owner, outside users.*

**Priority queue**

- **FR-12 (Must):** Queued requests are dispatched in strict tier order (P0 before P1 before P2), and first-in, first-out within a tier. This is changed only by the starvation rule chosen in OQ-3. *Serves: all.*
- **FR-13 (Must):** A request can ask for a tier lower than or equal to its key's maximum tier. If it asks for a higher one, the request is rejected with 403 (it is not silently downgraded). With no tier given, the key's default tier is used. *Serves: owner, outside users.*
- **FR-14 (Must):** Each tier has a configurable maximum queue depth and maximum queue wait. A request arriving at a full tier is rejected immediately. A request that waits longer than its tier's maximum is removed and failed. Both cases return the matching error code with a retry-after hint. *Serves: all.*
- **FR-15 (Must):** If a client disconnects or cancels, its queued request is removed from the queue. A running request is stopped wherever the engine allows it. Either way, the capacity is released. *Serves: all; cost control.*
- **FR-16 (Must):** A configurable maximum total time applies to each request. A client may set a shorter one, but never a longer one. *Serves: TextAuditAI (60 s budget), all.*
- **FR-17 (Must):** A running request is never preempted (killed or paused) in M1. Priority affects only which queued request starts next. *Serves: all.*

**Usage and cost**

- **FR-18 (Must):** For each key, the service records the request count, input and output tokens, queue wait time and generation time. Outcomes are recorded too, including rejections by reason. These counters survive a service restart. *Serves: owner.*
- **FR-19 (Must):** Per-key quotas are enforced: requests per minute and tokens per day (and per month if OQ-4 calls for it). A request over quota is rejected with the quota error and the time the quota resets. *Serves: outside users, owner.*
- **FR-20 (Must):** A global cost guard tracks estimated spend for the current month. It applies the budget rule chosen in OQ-5 when the warning and cap thresholds are crossed. The operator can read the current estimate and both thresholds. *Serves: owner.*
- **FR-21 (Must):** The operator can get a usage report per key and in total, for a chosen day or month, as JSON. *Serves: owner.*

**Operations**

- **FR-22 (Must):** A liveness endpoint reports that the process is up. A readiness endpoint reports whether the model is loaded and the service can take work. While the model is loading, generation requests either wait in the queue (within the queue-wait limit) or get the model-warming error. No queued request is silently dropped. *Serves: all.*
- **FR-23 (Must):** All configuration (model choice, limits, tiers, quotas, budget, model cache path, ports) is set through environment variables or a config file referenced by one. Every variable is listed in a committed `.env.example` with placeholder values. No secret is committed. *Serves: operator.*
- **FR-24 (Must):** The service can run with a mock engine that needs no GPU and no model weights. The full automated test suite, including priority-ordering and quota tests, passes on a GPU-less Mac with it. *Serves: development.*
- **FR-25 (Must):** Model weights are never stored in the repository. Their cache location is configurable, and by default it is the engine's standard cache or `~/.cache/lean-llm-serve/models/`. *Serves: operator.*
- **FR-26 (Must):** Request logs hold metadata only (time, key ID, tier, model, token counts, queue wait, duration, outcome), following the retention rule chosen in OQ-8. Prompt and completion content is not logged unless OQ-8 allows it. *Serves: outside users, owner.*
- **FR-27 (Must):** The repository has the packaging needed to run the service on one cloud host of the chosen provider. It also has a human-run deploy and teardown runbook, `deploy/RUNBOOK.md`, that names every step that creates or bills cloud resources. Agents never run those steps. *Serves: operator.*
- **FR-28 (Must):** User-facing docs cover the API reference (every endpoint, field and error code), an operator guide (configuration, keys, limits, usage, budget) and an outside-user onboarding guide. *Serves: all personas.*

**M2 extension points (reserved, not implemented)**

- **FR-29 (Must):** The request schema reserves fields for tool definitions, tool-call and tool-result messages, and a client-supplied session or conversation ID. In M1, a request that uses tool fields is rejected with the unsupported-feature error. A session ID is accepted and recorded in the request metadata, but it has no effect on generation. *Serves: M2 readiness.*

## 8. Non-Functional Requirements

Latency targets apply to a warm service on the chosen hosting, measured at the service boundary.

- **NFR-1 Service overhead:** excluding generation time, the service adds at most 50 ms p95 per request (auth, quota check, queueing with an empty queue, response). Measured locally with the mock engine at 20 concurrent requests.
- **NFR-2 Priority latency:** with any number of lower-tier requests queued, a new P0 request starts within the time it takes for one engine slot to free up. With the mock engine at 50 queued P1 and P2 requests, 100% of P0 requests start before any P1 or P2 request that was queued earlier. Measured by a local load test.
- **NFR-3 Throughput floor:** on the chosen deployment, warm, a single request generates at least 30 output tokens per second. With the chosen model this lets a TextAuditAI-shaped request (about 1,600 input tokens, 1,500 output tokens, schema-constrained) finish in 60 s or less at p95 when no other P0 work is queued.
- **NFR-4 Interactive responsiveness:** warm, a DebatingAgents-shaped moderator decision (JSON, 256 output tokens max) finishes in 10 s or less at p95. If streaming is in scope, time to first token for a P0 request with no P0 queue is 2 s or less at p95.
- **NFR-5 Concurrency:** the service handles at least 4 simultaneous in-flight requests (if the engine supports batching) and accepts at least 100 queued requests without errors or memory growth over 10 minutes of sustained load. Measured with the mock engine.
- **NFR-6 Cold start:** if the idle policy (OQ-10) allows the model or host to stop, the first request after idle either finishes within the cold-start limit chosen in OQ-10 or receives the model-warming error with a retry-after hint. It never hangs past its timeout.
- **NFR-7 Idle cost:** monthly cost when no requests are made stays at or below the idle-cost target chosen in OQ-5 and OQ-10.
- **NFR-8 Active cost:** monthly spend never goes past the hard cap from OQ-5 by more than the cost of the requests already running when the cap was reached.
- **NFR-9 Footprint:** the M1 deployment runs on one host with no more than two long-running processes or containers (the service and the inference engine) plus at most one embedded or file-based store. No other services.
- **NFR-10 Availability:** there is no uptime SLA in M1. After a crash, the service restarts automatically within 2 minutes. Requests that were queued or running when it crashed fail with a retriable error and are not silently lost. Usage counters lose at most the last 60 seconds of data.
- **NFR-11 Local test time:** the full automated test suite runs on a GPU-less Mac with the mock engine in 5 minutes or less, without network access to model hubs or cloud APIs.
- **NFR-12 Secret hygiene:** no API key, token or credential appears in the repository, in logs or in error responses. This is checked by an automated secret scan in the quality gate.

## 9. Priority and Access Policy

**Who can access.** Only holders of a valid API key issued by the owner. There is no self-service signup. The owner holds one or more keys at the owner tier. Outside users each get their own key (who they are is OQ-1). Unauthenticated requests are refused.

**Tiers (proposed, final semantics in OQ-2 and OQ-3):**

| Tier | Meaning to users | Who gets it by default |
|---|---|---|
| **P0 - Owner interactive** | Runs first. Meant for a person waiting at a screen. Lowest queue wait. | Owner keys only. |
| **P1 - Standard** | Runs when no P0 work is waiting. Short waits are normal when the owner is active. | Outside users, and the owner's less latency-sensitive apps (for example the tutor). |
| **P2 - Batch** | Runs only when nothing at P0 or P1 is waiting. Can wait minutes. Longest allowed queue wait. | Any key that asks for it per request (for example evaluation runs or bulk jobs). |

**How a request gets its priority.** Each key has a default tier and a maximum tier. A request may ask for any tier from P2 up to its key's maximum. It may never go higher. The tier in effect and the queue wait are returned on each response so callers can see how they were treated. The proposal is in OQ-2.

**Fairness and starvation.** Strict priority can starve P2 and even P1 under sustained P0 load. The proposed rule is in OQ-3.

**Quotas and usage limits (proposed defaults, final values in OQ-4):** every non-owner key has a requests-per-minute limit and a daily token limit. Owner keys have no quota by default, but they still count toward the global budget. Limits apply per key and are reported in usage.

**Cost limits as product rules (final values in OQ-5):**

1. There is a monthly budget with two thresholds, warn and hard cap.
2. When the warn threshold is crossed, the operator is notified through a status shown in the usage report and the readiness response. Service is unchanged.
3. When the hard cap is reached, the service applies the rule chosen in OQ-5 (proposed: refuse non-owner keys and keep serving the owner up to a small owner-only overrun, then refuse everyone).
4. Hosting costs while idle count toward the budget. The idle policy is in OQ-10.

**Data policy.** Prompts and completions are handled only to serve the request. What is logged and for how long is in OQ-8.

## 10. Success Metrics

- **SM-1:** For each reference use case, a replay harness in this repository (not in the reference repos) sends requests shaped like that app's real requests against the deployed service. 100% of schema-constrained responses are valid against their schema across 50 runs per shape.
- **SM-2:** TextAuditAI-shaped requests finish in 60 s or less in at least 95% of 50 runs on the deployed service. At least 80% of the edits returned pass the app's own edit-validation rules (exact quote, unique and non-overlapping). This is measured by reimplementing those rules from the documented contract, not by running the app.
- **SM-3:** In the local priority load test (NFR-2), P0 ordering is correct in 100% of trials, and no request is lost.
- **SM-4:** Actual spend in the first full month of use is at or below the hard cap, and idle cost is at or below the target in NFR-7.
- **SM-5:** The owner can onboard an outside user (create key, set tier and quota, hand over docs) in 10 minutes or less without a redeploy, and can revoke them in 1 minute or less.
- **SM-6:** A first deploy from the runbook by the owner takes 60 minutes or less of hands-on time, and teardown leaves no billed resources behind.

## 11. Roadmap

### M1 - LLM serving (in scope for this PRD)

Everything in sections 4 and 7: authenticated chat-style generation with schema-constrained JSON, priority queue, per-key tiers and quotas, global cost guard, usage reporting, mock engine, packaging and runbook for one host, and docs. Built only after this PRD is approved (Gate 1) and the design is approved (Gate 2).

### M2+ - Agentic application support (direction, not requirements)

This list is direction only. None of it is built until the human approves an M2 PRD revision.

- **Memory management:** conversation and session state held on the server, summarization or windowing for long contexts, and possibly per-user long-term memory (which may need embeddings).
- **Tool calls:** model-issued tool calls with a runtime that executes them: web search, local tools, and connections to MCP servers. Includes the sandboxing and permission model for tools.
- **Multi-turn agent loops:** the service drives plan, act and observe cycles for a client, with step limits and budgets per loop.
- **Multi-agent setups:** several agent roles that share or pass context. Covers patterns like DebatingAgents' moderator and speakers, run on the server side.
- **First target:** an agentic, multi-turn version of TextAuditAI. For example, iterating on a rewrite across turns while keeping the user's accepted and rejected edits as memory, and optionally checking facts or style references through tools.
- **Also unblocked by M2:** DebatingAgents' web-search persona builder.

**What M1 must avoid blocking:**

1. The API shape must be able to carry tool definitions, tool calls and tool results, and session IDs, without a breaking change (FR-29).
2. The priority queue and scheduler must accept work from an in-process caller (a future agent runtime) as well as from HTTP. An agent loop's many model calls must be able to share one tier, one budget and one usage record.
3. Usage and budget accounting must be able to attribute many model calls to one session or loop.
4. The chosen model and engine should support tool-call-style output and long contexts (at least 16k tokens), even though M1 does not use tool calls.
5. Nothing in M1 should assume requests are stateless forever. For example, the storage for usage data should not rule out adding session state later.

## 12. Assumptions

- **A-1:** The owner is also the operator and the only person who issues keys.
- **A-2:** There are few outside users (proposed at most 10) and they are trusted to some degree, not anonymous members of the public.
- **A-3:** The workloads are English text. Prompts are a few thousand tokens at most, and outputs are about 1,500 tokens at most.
- **A-4:** One GPU host (or one CPU host if the chosen model is small enough) in one region is enough for the expected load.
- **A-5:** The hosting provider, inference engine, model(s) and language and stack are chosen by the human at Gate 2 from architect ADRs. This PRD constrains them only through the requirements above.
- **A-6:** An open-weight model that fits the budget can produce TextAuditAI-quality edits. SM-2 tests this. If it fails, model choice or budget will be revisited.
- **A-7:** Moving any reference app to this service happens outside this project.

## 13. Open Questions

Each question can be answered in one line, for example "OQ-1: B".

- **OQ-1: Who are the outside users?**
  - A) Only people the owner knows personally (friends and collaborators), at most 10, with keys issued by hand.
  - B) A small invited group (up to about 50) that may include people the owner does not know personally.
  - C) The public, with open signup.
  - **Recommendation: A.** It keeps abuse risk, support and quotas simple. C is out of scope (no signup in M1).

- **OQ-2: How is a request's priority assigned?**
  - A) Fixed per key. The key's tier is always used.
  - B) Per key with a ceiling. The key has a default and a maximum, and a request may ask for any tier at or below the maximum.
  - C) Fully per request. The caller picks any tier, and only the quota limits use.
  - **Recommendation: B.** It lets the owner send bulk work at P2 without competing with themselves, and outsiders cannot move themselves up.

- **OQ-3: How are lower tiers protected from starvation?**
  - A) Strict priority, no protection. P2 may wait until it times out.
  - B) Aging. A queued request moves up one tier after waiting longer than a configurable time (for example 60 s for P2 to P1), but never into P0.
  - C) Reserved share. At least 1 in N dispatches goes to the oldest lower-tier request.
  - **Recommendation: B.** It is easy to explain and test, and it keeps P0 strict.

- **OQ-4: What are the default usage limits for outside users?**
  - A) 10 requests per minute and 100k tokens per day per key.
  - B) 30 requests per minute and 500k tokens per day per key.
  - C) No quotas, only the global budget.
  - **Recommendation: A.** Start conservative, because the operator can raise limits per key without a redeploy.

- **OQ-5: What is the monthly budget, and what happens at the cap?**
  - A) $50 per month hard cap (warn at 80%). At the cap, refuse non-owner keys and keep serving the owner up to 110%, then refuse everyone.
  - B) $150 per month hard cap (warn at 80%), with the same behavior as A.
  - C) Same as A or B, but at the cap stop serving everyone at once.
  - **Recommendation: A, with the dollar figure set by you.** The behavior matters more than the number. A GPU host that is always on usually costs more than $50 per month, so this choice is tied to OQ-10.

- **OQ-6: Which API shape should the service follow?**
  - A) The widely used "OpenAI-compatible" chat-completions shape, which most open-weight engines and client libraries already speak.
  - B) An Anthropic-Messages-compatible shape, which matches how the reference apps call models today.
  - C) A custom minimal API.
  - **Recommendation: A.** It is the de facto standard for open-weight serving, needs the fewest extra parts and works with stock clients (including the tutor's framework). It is an interface standard, not a closed backend.

- **OQ-7: Is streaming in M1?**
  - A) Yes, optional per request.
  - B) No, deferred to a later milestone.
  - **Recommendation: A**, if the chosen engine provides it at little cost. Otherwise B. No reference app strictly needs it today, but outside users and interactive chat expect it.

- **OQ-8: What is the data and logging policy for prompts and completions?**
  - A) Never store content. Metadata only, kept 30 days.
  - B) Metadata 30 days. Content stored only for owner keys, for debugging, kept 7 days.
  - C) Store all content for 30 days.
  - **Recommendation: A.** It is the simplest privacy promise to outside users and the smallest data to protect.

- **OQ-9: How many models are served at once in M1?**
  - A) One general model.
  - B) One general model plus one small fast model for short JSON tasks such as moderator decisions, both loaded together.
  - C) Several models swapped on demand.
  - **Recommendation: A.** It is the leanest and fits one host. Revisit if SM-1 or SM-2 shows a gap.

- **OQ-10: What should the service do when idle?**
  - A) Always on. No cold start, highest idle cost.
  - B) Scale the GPU host to zero after N minutes idle. Cold start of several minutes is acceptable, and the warming error tells callers to retry.
  - C) Always on only during set active hours, and off outside them.
  - **Recommendation: B**, if the chosen provider supports it simply. Otherwise C. The owner's use is bursty and low volume.

Decisions that come to you at Gate 2 through architect ADRs, not here: hosting provider, inference engine, specific model(s) and language and stack.

## 14. Review Log

| ID | Reviewer | PRD version | Comment (short) | Decision | Reason |
|---|---|---|---|---|---|
| (none yet) | | | | | |

## 15. Disputed - for Human Decision

(none)

## 16. Changelog

- **v1 - 2026-11-20 -** First draft. Defines the M1 scope (authenticated serving of open-weight models, priority queue, quotas, cost guard, mock engine, runbook and docs) and the M2+ direction. Workloads are summarized from the three reference use cases. Product-level open questions OQ-1 to OQ-10 are proposed.

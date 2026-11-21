# API reference

lean-llm-serve serves one open-weight model through an OpenAI-compatible chat-completions API. This page lists every endpoint, request field, response shape and error code, as implemented in `src/lean_llm_serve/`.

Base URL: `https://<gateway-ip>/v1` for the deployed service (placeholder, you are given the real address with your key). Locally with the mock engine: `http://127.0.0.1:8000` (see the operator guide).

## Authentication

Send the key as a bearer token:

```
Authorization: Bearer lls_...
```

- Every endpoint except `GET /healthz` and `GET /readyz` needs a valid key. A missing, malformed, unknown or revoked key returns `401 unauthenticated`. The message never echoes the key.
- The tier (P0 admin or P1 invited) comes from the key only. A request cannot choose or raise it.
- Ten failed authentications from one IP address within 60 seconds block that address for 5 minutes (`429 rate_limit_exceeded` with a retry-after, even for a valid key).

## Endpoints

| Method and path | Auth | Purpose |
|---|---|---|
| `POST /v1/chat/completions` | any key | Generate a chat completion, JSON or SSE stream |
| `GET /v1/models` | any key | The one served model and its context length |
| `GET /healthz` | none | Liveness: the process is up |
| `GET /readyz` | none | Readiness: engine state and budget warning flag |
| `GET /admin/usage` | P0 only | Per-key usage, awake time, budget and alert status for one UTC day |
| `GET /chat` (and `GET /chat/<file>`) | none | The web chat page (static files, not part of the API; see below) |

Any other path returns `404 not_found` ("no such endpoint") in the standard error shape. Other framework-level HTTP errors (for example a wrong method) come back as `400 invalid_request`.

### POST /v1/chat/completions

Request body (JSON object, at most `MAX_BODY_BYTES`, default 1 MiB):

| Field | Type | Default | Rules |
|---|---|---|---|
| `messages` | list of `{role, content}` | required | Non-empty. `role` is `system`, `user` or `assistant`; `content` must be a string. |
| `model` | string | the served model | Optional. If given it must equal the served model name (see `GET /v1/models`), otherwise `invalid_request` with `param: "model"`. |
| `max_tokens` | integer | your tier's output cap | At least 1, at most the cap: P0 2048, P1 1024 by default. Over the cap is `invalid_request` (400) naming the limit. `max_completion_tokens` is accepted as an alias and wins if both are sent. |
| `temperature` | number | engine default | 0 to 2. |
| `top_p` | number | engine default | 0 to 1. |
| `stop` | string or list | none | A string, or a list of at most 4 strings. |
| `seed` | integer | none | |
| `n` | integer | 1 | Must be 1 if given. |
| `stream` | boolean | false | `true` returns server-sent events. |
| `stream_options` | object | none | `{"include_usage": true}` adds a final usage chunk. |
| `response_format` | object | text | `{"type": "text"}`, or `{"type": "json_schema", "json_schema": {"schema": {...}}}`. See below. |
| `session_id` or `user` | string | none | 1 to 64 characters of `A-Z a-z 0-9 _ -`. `session_id` wins if both are sent. Accepted for forward compatibility; it has no effect on generation and is not stored. |

Other fields from the OpenAI API (for example `frequency_penalty`) are ignored.

Input limit: the prompt must fit your tier's input limit (6144 tokens by default for both tiers), checked before queueing. Over it is `413 request_too_large` with `param: "messages"`. Counting never wakes the GPU; while the engine is asleep the service estimates tokens (characters divided by 3).

Client timeout: header `x-lls-timeout-s: <seconds>` can shorten the total time for the request (queue wait plus generation) but never lengthen it beyond the server limit `REQUEST_TIMEOUT_S` (default 120). A non-positive or non-numeric value is `invalid_request`.

**Structured output.** With `response_format` of type `json_schema`, a success always carries JSON that parses and validates against your schema. If the model's output does not, you get `502 structured_output_failed`, never a success with invalid JSON. Restrictions:

- `stream: true` together with `json_schema` is rejected with `unsupported_feature` (`param: "stream"`).
- The schema keywords `pattern` and `patternProperties` are rejected with `unsupported_feature`. Use `enum`, `minLength` or `maxLength`.
- Recursive schemas are unsupported. A cyclic `$ref`, `$dynamicRef`, `$recursiveRef`, a `$ref` that is not a JSON pointer (such as `#name`), or more than 8 `$ref` in one schema is rejected with `unsupported_feature`. Local pointer refs like `#/$defs/name` that do not loop still work.
- A schema that is not valid JSON Schema is `invalid_request`. Remote `$ref` targets are never fetched.
- Any `response_format.type` other than `text` or `json_schema` is `unsupported_feature`.
- The schema may nest at most 64 levels (`unsupported_feature` beyond that), and the model's output may nest at most 16 levels of arrays or objects. Output nested deeper than 16 is `502 structured_output_failed`, not a server error.

**Reserved fields (M2).** The tool fields `tools`, `tool_choice`, `parallel_tool_calls`, `functions`, `function_call`, messages with role `tool` or `function`, and message fields `tool_calls`, `tool_call_id`, `function_call` are rejected with `400 unsupported_feature` (`param` names the field). Agentic support is planned for a later milestone and is not available.

**JSON response (HTTP 200):**

```json
{
  "id": "chatcmpl-<24 hex characters>",
  "object": "chat.completion",
  "created": 1767225600,
  "model": "qwen3-30b-a3b-instruct-2507",
  "choices": [
    {"index": 0, "message": {"role": "assistant", "content": "..."}, "finish_reason": "stop"}
  ],
  "usage": {"prompt_tokens": 12, "completion_tokens": 30, "total_tokens": 42}
}
```

`finish_reason` is `stop` or `length`. Response headers on every successful call:

- `x-lls-tier`: `P0` or `P1`, the tier your key got.
- `x-lls-queue-wait-ms`: how long the request waited for a slot.

**Streaming (`stream: true`).** The response is `text/event-stream`. Frames are `data: {...}` lines, each a `chat.completion.chunk`: a first chunk with `delta: {"role": "assistant", "content": ""}`, one chunk per piece of text (`delta: {"content": "..."}`), a chunk with an empty `delta` and the `finish_reason`, then, only if `stream_options.include_usage` is true, a last chunk with `"choices": []` and the `usage` object. The stream ends with `data: [DONE]`. Errors that happen before the first byte are normal HTTP errors. A failure after the stream has started is sent as one `data: {"error": {...}}` frame followed by `data: [DONE]`.

If the client disconnects, the queued or running request is cancelled and its slot is freed (the server logs status 499; nothing useful reaches the client).

### GET /v1/models

```json
{"object": "list", "data": [{"id": "qwen3-30b-a3b-instruct-2507", "object": "model", "created": 0,
  "owned_by": "lean-llm-serve", "context_length": 8192}]}
```

`context_length` is the per-request context window (`MODEL_CONTEXT_TOKENS`); input plus output must fit in it.

The response carries an `x-lls-tier` header with the tier of the key that made the request, `P0` or `P1`. It is the only response header added since M1; the body, status and errors are unchanged. The web chat page reads it to show which data notice applies.

Data handling for invited (P1) keys: prompts and answers are not stored by the service. They are processed by a third-party GPU provider (RunPod Secure Cloud) while the engine runs, under that provider's own terms; see [onboarding](onboarding.md#what-happens-to-your-text). Admin (P0) content is stored for the configured retention period (see the operator guide).

### GET /chat (web chat page)

A small browser chat page served by the gateway itself. It is a client of the API above (it calls `GET /v1/models`, `POST /v1/chat/completions` with `stream: true`, and `GET /readyz`) and has no private route or extra privileges.

- `GET` and `HEAD /chat` return the page. `GET` and `HEAD /chat/<file>` return its fixed set of files (`app.css`, `app.mjs`, `api.mjs`, `sse.mjs`, `errors.mjs`, `retry.mjs`, `trim.mjs`, `markdown.mjs`, `conversation.mjs`, `icon.svg`, `index.html`). These routes need no key, set no cookie, and answer `304` to a matching `If-None-Match` (`ETag`).
- Any other path under `/chat/` (including `/chat/` itself), encoded path tricks and other methods get the standard `404 not_found` (or the method error) in the usual error shape.
- UI responses (and only they) carry a Content-Security-Policy that allows scripts, styles, images and connections from the page's own origin only, plus `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a restrictive `Permissions-Policy`, `Cross-Origin-Opener-Policy` and `Cross-Origin-Resource-Policy: same-origin`, and `Cache-Control: no-cache`. API responses do not carry these headers.
- With `UI_ENABLED=0` the `/chat` routes do not exist and return `404 not_found`.
- There is no HTTP-to-HTTPS redirect: use the full `https://<gateway-ip>/chat` address.

### GET /healthz

`{"status": "ok"}` whenever the process is up. No auth, never touches the engine.

### GET /readyz

```json
{"status": "ok", "engine": "asleep", "budget_warn": false}
```

- `engine` is one of `asleep`, `waking`, `ready`, `draining`. The gateway answers `status: ok` in every state; check `engine` to know whether a request will be served at once. `asleep` is normal when idle: the first request wakes the engine.
- `budget_warn` is true once the month's spend estimate reaches the warn stage (70 percent by default). It is a flag only; no figures are exposed.
- Probes never wake the engine.

### GET /admin/usage (P0 keys only)

A P1 key gets `403 forbidden`. Optional query `?day=YYYY-MM-DD` (UTC, default today); anything else is `invalid_request` (`param: "day"`).

```json
{
  "day": "2026-01-15",
  "keys": [{"key_id": "a1b2c3d4e5f6", "name": "friend-1", "tier": "P1", "requests": 4, "tokens": 900,
            "gpu_s": 31.5, "wakes": 1}],
  "awake": {"p0_s": 600.0, "p1_only_s": 45.0, "p1_allowance_s": 7200},
  "budget": {"month": "2026-01", "estimate_usd": 3.1, "budget_usd": 20.0, "pct": 15.5, "stage": 0,
             "capped": false, "p1_blocked": false, "awake_s": 4000, "wakes": 7, "wake_failures": 0},
  "alerts": {"state": "ok", "sender": "smtp", "to": ["a***@example.com"], "month": "2026-01", "alerts": []}
}
```

`gpu_s` is an allocation (generation time plus the start-up time of wakes that key triggered), not a measurement of exclusive use. `stage` is 0 or the percentage reached (70, 85, 100). `alerts.state` is the alert-sender state (see the operator guide).

## Errors

Every error uses one shape:

```json
{"error": {"message": "...", "type": "rate_limit_error", "code": "queue_full", "param": null, "retry_after_s": 12}}
```

`param` names the offending field when there is one, else `null`. `retry_after_s` and the HTTP header `Retry-After` (seconds) are present only on the six retry codes below. Messages never contain your prompt, output or key.

| `code` | HTTP | `type` | Retry-after | Meaning and what to do |
|---|---|---|---|---|
| `unauthenticated` | 401 | `authentication_error` | no | Missing, malformed, unknown or revoked key. |
| `forbidden` | 403 | `permission_error` | no | The key's tier may not use this endpoint (`/admin/usage` is P0 only). |
| `invalid_request` | 400 | `invalid_request_error` | no | Bad JSON or field value; `param` says which. |
| `unsupported_feature` | 400 | `invalid_request_error` | no | A recognized but unavailable feature (tool fields, `stream` with `json_schema`, `pattern` keywords, recursive or excess `$ref`, unknown `response_format` type). |
| `request_too_large` | 413 | `invalid_request_error` | no | Body over `MAX_BODY_BYTES`, or input over the tier's input token limit. |
| `not_found` | 404 | `invalid_request_error` | no | No such endpoint. |
| `quota_exceeded` | 429 | `rate_limit_error` | yes | The daily token quota would be exceeded. Resets at 00:00 UTC; retry-after is the time to then. The quota reserves `prompt + max_tokens` up front and refunds the unused part afterwards, so a large `max_tokens` can trip it early. |
| `rate_limit_exceeded` | 429 | `rate_limit_error` | yes | Requests per minute exceeded; or the failed-auth throttle; or (P1 only) a wake limit. For wake limits the message names `p1_wakes` (this key's wake-ups for the day are used up) or `p1_awake` (the shared daily P1 GPU-time allowance is used up); both reset at 00:00 UTC. |
| `queue_full` | 429 | `rate_limit_error` | yes | Your tier's queue is at its depth limit. Retry after the hint. |
| `queue_wait_timeout` | 503 | `server_error` | yes | The request waited longer than its tier's maximum wait (P0 300 s, P1 120 s by default). Also returned, with retry-after 30 s and the message "the service is restarting; retry shortly", to every queued request when the service shuts down normally (see Restarts). |
| `model_warming` | 503 | `server_error` | yes | The engine is asleep or starting. P1 gets this at once and triggers the wake; P0 waits in the queue and gets this only if the start-up outlasts its wait. Retry after the hint. |
| `generation_timeout` | 504 | `server_error` | no | The engine did not finish within the request's time limit. |
| `structured_output_failed` | 502 | `server_error` | no | The output did not parse or did not match the `json_schema`. Tokens are still charged. |
| `budget_cap_reached` | 429 | `rate_limit_error` | yes | The monthly GPU budget is used up (all tiers) or has reached the invited-user cutoff (P1 only). Retry-after is the start of the next UTC month. |
| `internal_error` | 500 | `server_error` | no | Unexpected server fault. |

The six codes that carry a retry-after: `quota_exceeded`, `rate_limit_exceeded`, `queue_full`, `queue_wait_timeout`, `model_warming`, `budget_cap_reached`.

## Restarts

On a normal stop (SIGTERM, for example during an update) the service fails every queued request at once with `503 queue_wait_timeout` and `Retry-After: 30`, refuses new queued requests the same way, and lets requests that are already running finish before it exits. Retry after the hint. If the service crashes or the host is lost, there is no error body: your client sees a connection error or a dropped stream. That is also safe to retry.

## Priority, quotas and limits

- **P0 (admin)** requests always start before any queued P1 request and may use every engine slot. Running requests are never preempted.
- **P1 (invited)** requests start only when no P0 request is queued and a P1 slot is free (at most 3 of 4 slots by default, so one stays free for P0). Among P1, the longest-waiting request goes first, one running request per key at a time.
- Default P1 limits: 10 requests per minute, 100,000 tokens per day, output cap 1024, input cap 6144, queue depth 10, queue wait 120 s. Admin keys have no per-key quota by default. The operator can override quotas per key.
- Queue-full and wait-timeout retry hints are estimated from recent generation times, clamped to 5 to 600 seconds.

## Example

With any OpenAI-compatible client, set the base URL and key. Python (`openai` package; this snippet is not exercised by the test suite):

```python
from openai import OpenAI

client = OpenAI(base_url="https://<gateway-ip>/v1", api_key="lls_...")
reply = client.chat.completions.create(
    model="qwen3-30b-a3b-instruct-2507",
    messages=[{"role": "user", "content": "Say hello in five words."}],
    max_tokens=32,
)
print(reply.choices[0].message.content)
```

The same call with `curl`:

```
curl -sS https://<gateway-ip>/v1/chat/completions \
  -H "Authorization: Bearer lls_..." -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Say hello in five words."}],"max_tokens":32}'
```

Structured output (not streamed):

```
curl -sS https://<gateway-ip>/v1/chat/completions \
  -H "Authorization: Bearer lls_..." -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Name a color."}],"max_tokens":64,
       "response_format":{"type":"json_schema","json_schema":{"schema":{
         "type":"object","properties":{"color":{"type":"string"}},"required":["color"]}}}}'
```

Contributors can run the same requests against a local mock-engine server started in test mode (see the operator guide), using the test-only key `Authorization: Bearer p0:admin` or `p1:guest`; `tests/smoke.sh` does exactly this.

## Not available yet

Milestone 1 is LLM serving. Memory and sessions, tool calls, MCP and multi-agent support are planned for later milestones and are not implemented; the reserved fields above are rejected until then.

# Getting started (invited users)

You have been invited to use a small private language-model service. It speaks the same API as OpenAI's chat completions, so most tools and libraries work by changing the address and key. This page covers how to connect, what happens to your text, and what to expect when the service is busy or asleep.

## What you receive

From the person who runs the service you get two things:

- a base URL, written here as `https://<gateway-ip>/v1`
- an API key, which looks like `lls_...`

Keep the key private, like a password. It is shown to the operator once and cannot be recovered; if you lose it or think it leaked, ask for a new one (the old one can be revoked within seconds). Never put it in a public repository.

## Your first call

```
curl -sS https://<gateway-ip>/v1/chat/completions \
  -H "Authorization: Bearer lls_..." -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Say hello in five words."}],"max_tokens":32}'
```

With the Python `openai` package:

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

`GET /v1/models` shows the model name and its context length. Streaming (`"stream": true`) works. Full details are in the [API reference](api.md).

## What happens to your text

- **Not stored by the service.** Your prompts and the model's answers are not stored by the service: not in its database, its logs or its error reports. They exist only while your request is being handled.
- **Metadata is kept for 30 days.** For every request the service keeps the time, your key's id, tier, outcome (success or error code), token counts, queue wait and duration. It does not keep the text. This data is deleted automatically after 30 days.
- **Processed by a third-party GPU provider.** The model runs on a rented GPU from RunPod (Secure Cloud) that exists only while the service is awake. Your prompt is sent there to be processed, over an encrypted connection, and the answer comes back the same way. This means your text passes through infrastructure the service operator does not own. The service does not store your text, but it cannot make promises about what the GPU provider does under its own terms and policies, so do not send anything you would not be comfortable handing to a hosting provider (passwords, secrets, other people's private data).

## Priority and limits

Your key is an invited (P1) key. The operator's own apps (P0) always go first.

- When the operator is busy, your request may wait in line (you still get a normal answer, just later), or be refused with a retry hint. Under heavy operator use you may mostly see retry hints. That is expected.
- Defaults per key: 10 requests per minute, 100,000 tokens per day (counted in UTC; the quota resets at 00:00 UTC), up to 6144 tokens of input and 1024 tokens of output per request. The operator may have set different numbers for your key.
- `max_tokens` defaults to 1024 if you leave it out. A large `max_tokens` reserves quota up front (the unused part is returned when the request ends), so ask for what you need.
- One request per key runs at a time; extra requests from the same key queue behind it.

## When something goes wrong

Errors come back as JSON with a `code` and, where it makes sense, a retry hint in seconds (`retry_after_s` and a `Retry-After` header). A well-behaved client waits at least that long before retrying.

| What you see | What it means | What to do |
|---|---|---|
| `503 model_warming` | The GPU is asleep (it shuts down when idle to save money) or still starting. Your request woke it. A cold start takes up to about 5 minutes. | Wait for `retry_after_s` and try again. Do not send many retries; a second request while it is starting does not make it faster. |
| `429 queue_full` | Too many invited requests are waiting. | Retry after the hint. |
| `503 queue_wait_timeout` | You waited more than 120 seconds in line. It is also returned (with `retry_after_s` 30) if the service restarts while you wait. | Retry after the hint; a restart is quick. |
| `429 rate_limit_exceeded` | Over your requests-per-minute limit, or a daily wake limit. If the message says `p1_wakes`, your key has already woken the GPU twice today. If it says `p1_awake`, the shared daily GPU time for invited users is used up. | Wait for the hint. The daily limits reset at 00:00 UTC. |
| `429 quota_exceeded` | Your daily token quota would be exceeded. | Wait until 00:00 UTC, or ask the operator for more. |
| `429 budget_cap_reached` | The service's monthly GPU budget is used up (or has reached the point where invited users are paused). | Try again next month (the hint is the start of the next UTC month), or ask the operator. |
| `401 unauthenticated` | Missing, mistyped or revoked key. | Check the key. Ten wrong keys in a minute block your address for 5 minutes. |
| `400 invalid_request` or `413 request_too_large` | A field is wrong, or the input is too long. The `param` and message say which. | Fix the request. |
| `502 structured_output_failed` | You asked for JSON that matches a schema and the model did not produce it. | Retry, or simplify the schema. |
| `504 generation_timeout` | The answer took longer than the time limit (120 seconds). | Ask for a shorter answer. |

The first request after a quiet period is the one most likely to get `model_warming`. A plain `GET https://<gateway-ip>/readyz` (no key needed) shows `"engine": "ready"` when the GPU is up, `"waking"` while it starts, and `"asleep"` when idle.

## Tip: structured JSON output

To get JSON that always matches a shape, send `response_format` with a JSON Schema. You get either valid JSON or an error, never broken JSON:

```
curl -sS https://<gateway-ip>/v1/chat/completions \
  -H "Authorization: Bearer lls_..." -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"Name a color."}],"max_tokens":64,
       "response_format":{"type":"json_schema","json_schema":{"schema":{
         "type":"object","properties":{"color":{"type":"string"}},"required":["color"]}}}}'
```

Do not combine it with `"stream": true` (that is refused), and avoid the schema keywords `pattern` and `patternProperties` (refused); use `enum`, `minLength` or `maxLength` instead.

## What is not available

This is a plain language-model service. Tool calls, function calling, memory across requests and agent features are not available yet; requests that use them are refused with `unsupported_feature`.

## Who to contact

Ask the person who gave you the key (the operator) for a new key, higher limits or any question. Placeholder for the operator's contact: `<operator-contact>`.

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

## Using the web chat page

If you prefer a browser to curl, the service has a chat page at `https://<gateway-ip>/chat` (use the full https address the operator gave you; plain `http://` does not work). Bookmark it, and check that the address in the browser is exactly the one you were given before you enter a key: a look-alike page elsewhere could collect keys.

1. Open the address. Under "Enter your key", type or paste your `lls_...` key and press Continue. The page checks it and then shows the model name and whether it is ready, starting or asleep.
2. Type a message and press Send (on a computer Enter also sends and Shift+Enter adds a line; on a phone or tablet only the Send button sends). Answers appear as they are written. Stop cancels a running or waiting request, and any text already received stays, marked as stopped.
3. Other controls: New chat (clears the conversation), Forget key (clears the key and the conversation), Copy and Regenerate on answers, Retry after an error.

Things to know:

- **The key lives in the page only.** It is held in the page's memory, never saved in the browser, a cookie or the address bar, and is sent only to this service. Reloading or closing the tab forgets it and you enter it again. Your browser's password manager may offer to fill it; on a shared computer, do not let a browser or extension save it.
- **No history.** The conversation exists only in the open page. Reload or close it and it is gone (the browser asks you to confirm first if the conversation is not empty; on iOS Safari that prompt is best effort). Copy anything you want to keep.
- **Long conversations.** The whole conversation is sent with every message, so it eventually exceeds the input limit. The page then says the conversation is too long and offers New chat or "Continue with recent turns only", which leaves out the oldest turns (it tells you so) and resends. It never does this without your click.
- **Waiting and cold starts.** If the GPU is asleep the page says the model is starting and that a cold start can take up to about 5 minutes. It retries by itself after the service's hint, only when the service reports the model as starting or ready (it never retries into a sleeping model), at most 5 times; after that, or if the start fails, it offers a manual Retry. Errors are shown in plain language with when to retry; your message stays in the box.
- **Priority and limits are the same as the API.** Chat uses your key, so the limits below apply to it.
- **Text is shown safely.** Answers are shown as plain text with basic formatting (paragraphs, lists, bold, italic, code, links). Raw HTML is shown as text. Links are shown with their host in brackets and open only when you click, in a new tab.
- **What is stored (invited key).** Your messages and answers are not stored by the service, and the chat page adds no storage of its own. The page also shows this notice after you enter your key. Prompts are processed by a third-party GPU provider, which the service does not control (see "What happens to your text" below).
- **Admin keys differ.** If you were given an admin (P0) key, the page tells you that your messages and answers are stored by the service, that answers the service finished are stored for the number of days the operator configured (30 by default) even if the connection dropped, that an automatic retry may store a second copy, and that prompts are processed by a third-party GPU provider.

## What happens to your text

- **Not stored by the service.** Your prompts and the model's answers are not stored by the service: not in its database, its logs or its error reports. The service keeps them in memory only while your request is being handled.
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

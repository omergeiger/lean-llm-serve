# lean-llm-serve

A small, cloud-hostable service that serves one open-weight language model through an OpenAI-compatible chat-completions API, with a two-tier priority queue (admin first, invited users on spare capacity), hand-issued API keys with quotas, per-tier retention, an in-service spend meter, and an on-demand GPU that sleeps when idle.

It also serves a small browser chat page at `/chat` (same process, no extra service; switch off with `UI_ENABLED=0`).

Roadmap: Milestone 1 (this repository) is LLM serving, and Milestone 1.5 adds the web chat page (no history or memory: a reload clears the conversation). Support for agentic applications (memory, tool calls, MCP, multi-agent) is planned for later and is not available yet; the API rejects those fields with `unsupported_feature`.

## Quick start (no GPU, no cloud)

From this directory, with Python 3.12 in a project virtual environment (the full test suite also needs Node.js 22 or newer for the chat page's JavaScript tests):

```
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
uv pip install --python .venv/bin/python -e . --no-deps
tests/smoke.sh                                  # live server on loopback with the mock engine
.venv/bin/python -m pytest                      # full test suite
```

To run the server by hand and create a key, see [docs/operator-guide.md](docs/operator-guide.md). With the server running, open `http://127.0.0.1:<port>/chat` in a browser and enter a key (test mode on loopback has no TLS; a deployed gateway uses `https://<gateway-ip>/chat`).

## Where to look

| You are | Read |
|---|---|
| Calling the API | [docs/api.md](docs/api.md) |
| Using the chat page | [docs/onboarding.md](docs/onboarding.md) (section "Using the web chat page") |
| An invited user | [docs/onboarding.md](docs/onboarding.md) |
| Running the service | [docs/operator-guide.md](docs/operator-guide.md) |
| Deploying or tearing down | [deploy/RUNBOOK.md](deploy/RUNBOOK.md), [docs/ui-manual-checklist.md](docs/ui-manual-checklist.md) (human browser check at first deploy) |
| Contributing | [docs/design.md](docs/design.md), [docs/adr/](docs/adr/), [docs/traceability.md](docs/traceability.md), [docs/threat-model.md](docs/threat-model.md) |
| Checking requirements | [docs/prd.md](docs/prd.md), [docs/traceability.md](docs/traceability.md) |

Configuration is environment variables only; every variable is listed in [.env.example](.env.example).

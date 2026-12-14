# lean-llm-serve

Lean self-hosting of one open-weight LLM for a small group: one admin and a few invited users. A small Python gateway puts an OpenAI-compatible chat-completions API in front of a llama.cpp engine and adds what a shared, self-paid model needs: two priority tiers (admin first, invited users on spare capacity), hand-issued API keys with quotas, per-tier retention, a monthly budget (a prepaid provider cap, with an in-service spend meter that refuses new generation and stops the GPU at the limit), and a GPU that is created when work arrives and terminated when idle. A small browser chat page is served at `/chat`.

For developers who want their own apps to call an open-weight model they host themselves, without a managed ML platform or an open-ended bill.

**Status:** Prototype: tested locally with a mock engine; not deployed yet.

![The /chat page on a local run with the mock engine: an admin key, the retention notice, one prompt and the mock's filler answer](projects/lean-llm-serve/docs/images/chat-page-mock.png)

*The browser chat page on a local run. The mock engine answers with filler words; a real deployment puts the model there.*

![Terminal trace: three invited (P1) requests and one admin (P0) request against two engine slots; the admin request is served at once while the invited ones queue](projects/lean-llm-serve/docs/images/priority-trace-mock.png)

*Priority tiers on the mock engine ([`examples/priority_trace.py`](projects/lean-llm-serve/examples/priority_trace.py)): the admin request, sent last, takes the spare slot at once; invited requests wait their turn.*

## Quickstart (no GPU, no cloud)

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/); the full test suite also needs Node.js 22 or newer (it runs the chat page's JavaScript tests). Everything installs into a project virtual environment.

```bash
git clone https://github.com/omergeiger/lean-llm-serve.git
cd lean-llm-serve/projects/lean-llm-serve
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
uv pip install --python .venv/bin/python -e . --no-deps
tests/smoke.sh                  # real server on loopback with the mock engine, a few requests, then stops
.venv/bin/python -m pytest      # full test suite, mock engine, no network
```

Run the server by hand with the mock engine and test keys, then open `http://127.0.0.1:8000/chat` and enter `p0:admin` as the key:

```bash
LLS_TEST_MODE=1 ENGINE_HOST=mock AUTH_MODE=test DEPLOYMENT_ID=dev TLS_MODE=off DATA_DIR=/tmp/lls-dev \
  .venv/bin/python -m lean_llm_serve
```

Real keys, tiers, limits and the budget are covered in the [operator guide](projects/lean-llm-serve/docs/operator-guide.md).

## Planned deployment

The deployment design is written up in [deploy/RUNBOOK.md](projects/lean-llm-serve/deploy/RUNBOOK.md): an always-on gateway on an Oracle Cloud Always Free VM, and a RunPod GPU pod running llama.cpp with Qwen3-30B-A3B-Instruct-2507, woken on demand. The runbook estimates about $14 for a typical month and is built around a $20 monthly cap. It has not been run yet: nothing here has been tested on a real cloud account or a real GPU, and the cost and speed figures are estimates.

## Repo map

| Path | What |
|---|---|
| `projects/lean-llm-serve/` | The product: service code (`src/`), tests, deploy files and docs (PRD, design, ADRs, API, operator guide, runbook) |
| `steering/lean-llm-serve/` | The human steering file and the agents' consensus file for each build cycle |
| `auto-outputs/lean-llm-serve/docs/` | One write-up per agent turn, per cycle |
| `loop.py`, `src/`, `config.yaml`, `TRY_IT.md` | The agent-team framework that built it |

## How it was built

Built with the [Adaptable Agent Team](https://github.com/omergeiger/adaptable-agent-team), history kept: a team of Claude Code agents (product manager, architect, backend, infra, security, QA, docs) worked in cycles on 2026-11-20 and 2026-11-21, steered through `steering/lean-llm-serve/human_directives.md`, with two human approval gates (PRD, then design) before any code. The commit history shows each cycle.

## License

[MIT](LICENSE)

Built by Omer Geiger - [omergeiger.com](https://omergeiger.com)

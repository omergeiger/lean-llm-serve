# lean-llm-serve (built on Adaptable Agent Team)

> **This is a private project repo**, created from the public template [omergeiger/adaptable-agent-team](https://github.com/omergeiger/adaptable-agent-team) with its history kept. It is not a GitHub fork. Here the agent team is adapted to build **lean-llm-serve**: a slim, cloud-hostable service that serves open-weight LLMs with a priority queue. Milestone 1 is LLM serving; Milestone 2 and later add support for agentic applications (memory, tool calls, MCP, multi-agent).
>
> - Project setup: `config.yaml`, `steering/lean-llm-serve/`, `src/resources/PROMPT.md`, `src/resources/loop-plugin/{agents,skills}/`
> - Deliverables: `projects/lean-llm-serve/` (created by the loop)
> - Template updates: `git fetch upstream && git merge upstream/main`. The `upstream` push URL is disabled. Changes to the generic framework are copied by hand into the template repo.
>
> The rest of this README is the template's documentation.

---

# Adaptable Agent Team

An open-source framework for multi-agent orchestration with Claude Code. Give it a goal and it puts together a team of agents with distinct roles who work on it together, one cycle at a time - each cycle a headless Claude Code session, with the agents handing off through a shared consensus file. It suits any task that benefits from several perspectives working in turn.

What sets it apart:

- **Any domain, not one fixed team.** The `/adapt` wizard turns the bare template into a team for your goal - a CV studio, a news-feed pipeline, a novel-writing room - generating the role sub-agents, the cycle prompt and the domain skills. Each domain lives on its own branch, so `main` stays a clean template.
- **Full tracking.** Every cycle logs the prompt sent to the orchestrator, the CLI's output and the cycle's metadata, and each persona's turn is written up in its own document. With `verbosity` on, the full transcript is kept as well, including every hand-off to a sub-agent. `/retrospect` reads a finished run and writes prioritized improvement notes for the team and the framework.
- **Control knobs.** Gated or continuous runs, `--cycles` caps, and per-run cadence, timeouts, model and git sync in `config.yaml`.
- **Clear human/agent split.** Humans steer through `human_directives.md` with standing directives, one-off overrides and answers to the agents' open questions; agents own `consensus.md`. The loop validates the consensus after every cycle and rolls back to the last good state on failure, with a circuit breaker after repeated errors.
- **Conventions that don't drift.** Domain rules (templates, rubrics, test gates) are packaged as skills loaded only into the headless loop sessions, so every cycle applies them the same way.

## Acknowledgments

Adaptable Agent Team builds on [Autonomous Company](https://github.com/MaxMiksa/Autonomous-Company) (formerly Auto-Company; MIT License, Copyright (c) 2026 jinmingyang and Copyright (c) 2025-2026 Zheyuan (Max) Kong and contributors), which itself grew from the [nicepkg/auto-company](https://github.com/nicepkg/auto-company) macOS edition. It reimplements that project's core ideas from scratch as a domain-agnostic Python template, and adds the features under "What sets it apart": adaptability to any domain, full tracking, control knobs and a clear human/agent split.

## Examples

Three complete adapted runs live on their own branches, so `main` stays a clean template. Compare a branch against `main` to see exactly what `/adapt` generated and what the team produced:

- [`example/personalized-feed`](../../tree/example/personalized-feed) - a team that builds a personalized news-feed pipeline (ingest, rank, render, feedback) in Python, with tests.
- [`example/cv-designer`](../../tree/example/cv-designer) - a team that turns a (fictional) candidate's raw material into a CV with several HTML layouts, a PDF and an ATS report.
- [`example/ai-tooling-digest`](../../tree/example/ai-tooling-digest) - the result of following [TRY_IT.md](TRY_IT.md): a two-agent team that publishes a daily digest of AI tooling news. Its digests are AI-generated summaries of public changelogs from a 2026-11-19 test run; they may contain errors and are not affiliated with the products mentioned.

Example data includes titles and excerpts of publicly available posts, kept for illustration; open an issue to request removal.

## Scope

- **LLM provider**: Claude only, via the Claude Code CLI (`--permission-mode bypassPermissions`). No multi-provider abstraction.
- **OS**: macOS only. No Linux/Windows/WSL scaffolding.

## Quick Start

1. **Set up the environment** (Python 3.13+):
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
2. **Adapt the framework to your domain.** Run the `/adapt` skill interactively in a Claude Code session at the repo root. It extracts what it can from your request, proposes a setup for your approval, then generates a sub-agent file per role, a tailored `PROMPT.md`, the domain skills, and a starter `steering/<name>/consensus.md` + `human_directives.md`. See `.dev-docs/example_cases.md` for ten worked adaptation cases.
3. **Review** `config.yaml` - `/adapt` has already set `active_project` and the `squad` roster; adjust cadence and toggles if needed (see below).
4. **Run the loop:**
   ```bash
   .venv/bin/python loop.py            # gated (single_cycle: true, the default): one cycle, then exit
   .venv/bin/python loop.py --cycles 3 # continuous (single_cycle: false): stop after 3 successful cycles
   ```
   `--cycles` only takes effect with `single_cycle: false`; in gated mode the loop always exits after one cycle.
   The loop detects an unadapted project (no `steering/<active>/consensus.md`) and exits, directing you to run `/adapt` first.

## Try It

[TRY_IT.md](TRY_IT.md) walks through the whole flow on a small team - two agents who publish a daily AI tooling digest - with the exact `/adapt` request to use, what to expect at each step, ready-to-paste prompts that check the generated files, and one- and three-cycle runs of the loop.

## Repo Structure

```
adaptable-agent-team/
├── README.md
├── CLAUDE.md                  # Directives for Claude Code sessions
├── LICENSE                    # MIT
├── TRY_IT.md                  # Hands-on walkthrough: /adapt a daily digest team and run it
├── loop.py                    # Main loop entrypoint
├── config.yaml                # Top-level config (active project, toggles)
├── requirements.txt
├── .claude/
│   └── skills/                # Human-run skills (never invoked by loop agents)
│       ├── adapt/             # Setup wizard: guides user to customize the framework
│       │   └── SKILL.md
│       └── retrospect/        # Post-run review: team- and framework-level improvement notes
│           └── SKILL.md
├── src/                       # Python loop machinery + resources
│   ├── consensus.py           # Reads/writes/validates the consensus.md relay baton
│   ├── git_sync.py            # Pre/post loop git commit+push
│   ├── plugin_check.py        # Preflight: loop-plugin agents/skills carry valid frontmatter
│   └── resources/
│       ├── PROMPT.md          # Cycle prompt template (orchestrator persona)
│       └── loop-plugin/       # Loop-only sub-agents + skills (never interactive)
│           ├── .claude-plugin/plugin.json
│           ├── agents/        # /adapt-generated role sub-agents (`loop-plugin:<role>`)
│           └── skills/        # Loaded per-cycle via `claude -p --plugin-dir`;
│                              #   holds framework loop skills + /adapt-generated domain skills
├── tests/                     # Unit tests (.venv/bin/python -m unittest discover -s tests)
├── .dev-docs/                 # Dev docs and scratchpads
│   └── example_cases.md       # Worked adaptation cases (end-to-end test recipes)
├── steering/                  # Human<->agent control channel (git-tracked)
│   └── <project-name>/
│       ├── consensus.md        # Relay baton (agent-owned)
│       └── human_directives.md # Steering file (human-owned, read-only to agents)
├── auto-outputs/              # Framework-generated process trail (partially git-tracked)
│   └── <project-name>/
│       ├── docs/              # Per-cycle by-products: one file per persona turn (tracked)
│       ├── logs/              # Loop audit trail: loop.log + cycle-NNNN/ folders (ignored)
│       └── memory/            # Consensus snapshots for restore (ignored)
└── projects/                  # Deliverables only - the domain product (git-tracked)
    └── <project-name>/        # Domain-native files; no framework stamps or subfolders
```

## Workflows

The recurring flows of operating the repo. Each links to the relevant detail under Core Concepts.

### 1. Adapt the framework to a domain (once per domain)
Run `/adapt` interactively at the repo root. The wizard extracts what it can from your request, triages the gaps, and proposes a setup before generating: one sub-agent file per role (`src/resources/loop-plugin/agents/` - every role is a sub-agent; the cycle session itself is the generic orchestrator), domain skills (`src/resources/loop-plugin/skills/`), a tailored `src/resources/PROMPT.md`, and starter steering files at `steering/<name>/` (`consensus.md` + `human_directives.md`), then sets `active_project` and `squad` in `config.yaml`. Agent files, skills, and `PROMPT.md` are **repo-global** - adapting a new domain replaces the previous one's versions. Review the generated files before the first run. See [Adapt Skill](#adapt-skill-human-facing-pre-launch).

### 2. Run the loop
Two operating modes, selected by `single_cycle` in `config.yaml`:

- **Gated / supervised** (`single_cycle: true`) - runs one cycle and exits. Inspect the result, edit `human_directives.md`, re-run. Recommended for the first runs of a new domain and whenever you want tight control. `git_sync` is typically off here.
  ```bash
  .venv/bin/python loop.py
  ```
- **Continuous / autonomous** (`single_cycle: false`) - the loop self-drives, sleeping `loop_interval_seconds` between cycles, until you stop it (Ctrl-C / SIGTERM finishes the in-flight cycle, then exits cleanly) or it trips the circuit breaker. Use `--cycles N` to cap successful cycles. `git_sync: true` is the usual pairing so every cycle is committed.
  ```bash
  .venv/bin/python loop.py            # run until stopped
  .venv/bin/python loop.py --cycles 5 # stop after 5 successful cycles
  ```

### 3. Steer the team between cycles
Edit `steering/<active>/human_directives.md` - the human's only write channel (agents read it, never write it). Add a numbered `## Cycle Overrides` entry (O1, O2, ...) for a one-off instruction that supersedes the consensus `## Next Action` (remove it once satisfied), a numbered `## Standing Directives` rule (D1, D2, ...) for a persistent constraint, or an entry under `## Answers` to resolve a question the agents raised in consensus `## Open Questions`. In continuous mode with `git_sync` on, the pre-cycle commit captures edits made between cycles. See [Human Directives File](#human-directives-file).

### 4. Review progress
- **`steering/<active>/consensus.md`** - current state at a glance: phase, what the last cycle did, the next action, and open questions.
- **`projects/<active>/`** - the actual deliverables to judge the work by.
- **`auto-outputs/<active>/docs/`** - per-cycle by-products: each persona's synthesized turn, named `cycle-NNNN-<timestamp>-<persona>-<slug>.md`.
- **`auto-outputs/<active>/logs/cycle-NNNN-<timestamp>/`** - per-cycle audit trail (`prompt.md`, `output.json`, `metadata.json`, and `transcript.jsonl` when `verbosity` is on).
- **History over time** - the per-cycle git history of `consensus.md` (with `git_sync`), or the `auto-outputs/<active>/memory/consensus-step-NNNN.md` snapshots when it is off.

### 5. Switch or re-adapt a project
Each project lives across three top-level spaces (`steering/`, `auto-outputs/`, `projects/`) but is self-contained within its named subfolder. Point the loop at a different project by changing `active_project` in `config.yaml`. To repurpose the framework for a new domain, re-run `/adapt` - remember it overwrites the repo-global agent/skill/`PROMPT.md` files for the previous domain.

### 6. When the loop stops itself
- **Unadapted project** (missing `steering/<active>/consensus.md`) - the loop exits immediately; run `/adapt`.
- **Validation failure or no-op cycle** - consensus is restored from the pre-cycle in-memory snapshot and the consecutive-error counter increments; five in a row trips the circuit breaker and exits. Check `auto-outputs/<active>/logs/loop.log` and the failing cycle's `metadata.json` / `output.json`. See [Consensus Validation & Recovery](#consensus-validation--recovery).
- **Rate limit / billing** - in continuous mode the loop waits before retrying; in gated mode it exits.
- **Cycle timeout** - if consensus was updated and still valid, progress is kept; otherwise the cycle counts as a failure.

### Developing the framework itself
`main` is the pristine, domain-agnostic template - adapt a domain on a **branch** so `main` stays generic and reusable. Framework dev notes live under `.dev-docs/` (`example_cases.md`); they are tracked but are not part of an operator's runtime.

## Core Concepts

### Active Project
- Each project has named subfolders across three top-level spaces: `steering/`, `auto-outputs/`, `projects/`.
- Exactly one project is active at a time, identified by `active_project` in `config.yaml`.
- The loop always operates on the active project.

### Project Workspace Layout
Each project's workspace spans three top-level directories, separated by purpose:

**`steering/<name>/` - human-agent control channel (git-tracked).**
- `consensus.md` - relay baton (agent-owned): current state, last cycle's work, next action, open questions.
- `human_directives.md` - steering file (human-owned, read-only to agents): standing directives, cycle overrides, answers to open questions.

**`auto-outputs/<name>/` - framework-generated process trail.**

*`docs/` (git-tracked) - per-cycle by-products.* Each persona's synthesized account of what it did this cycle. Flat directory (no role subfolders), named `cycle-NNNN-<YYYY-MM-DDTHH-MM-SS>-<persona>-<slug>.md` so sorting by name reproduces the real sequence. Files are made read-only by the loop at cycle end (write-once).

*`logs/` (git-ignored) - operational audit trail (loop-written, agents never write here).*
- `loop.log` - loop-level event log: cycle start/end, validation pass/fail, restores, circuit-breaker trips, rate-limit waits. Rotated when it grows large. Exempt from read-only finalization (live-appended).
- `cycle-NNNN-<timestamp>/` - one folder per cycle, containing:
  - `prompt.md` - the full assembled prompt sent to the orchestrator (PROMPT.md + guardrails + agent roster + injected human directives + injected consensus)
  - `output.json` - the CLI's final result message (cost, subtype, result text)
  - `transcript.jsonl` - full stream-json transcript when `verbosity` is on; includes every Task delegation, i.e. the per-worker prompts
  - `metadata.json` - exit code, duration, timed-out flag, consensus-validation outcome
- Retention: the loop prunes the oldest cycle folders beyond `max_cycle_logs`.

*`memory/` (git-ignored) - consensus snapshots for restore.*
- `consensus-step-NNNN.md` - immutable (read-only) numbered snapshot of consensus after each successful cycle. Used to restore on validation failure instead of a mutable .bak file. Also the audit trail when `git_sync` is off.

**`projects/<name>/` - deliverables only (git-tracked).** The domain-native product: code, reports, slides, digests - whatever the project is chartered to produce. Domain-native filenames, no cycle or persona stamps, no consensus/loop references. Updated in place as the canonical version. A human (or stakeholder) should be able to read this folder with no knowledge of the framework.

Deliverable vs by-product rule: deliverable = the artifact the project is chartered to produce (mutable, domain-native, stands alone if the process history is deleted); by-product = the agent's synthesized account of producing it (immutable, cycle-stamped, meaningful only as a trail). Agents write/update deliverables in `projects/<name>/`. The orchestrator writes one by-product per persona turn to `auto-outputs/<name>/docs/`, synthesized from each sub-agent's report (sub-agents write only deliverables).

### Loop Behavior
`loop.py` runs iterations. Each iteration makes **one** headless Claude Code CLI call (the orchestrator session); worker agents are subagents the orchestrator delegates to *within* that session via the Task tool. The loop never invokes workers directly.

Each iteration:
1. Pre-iteration: `git add -A && git commit && git push` (if git_sync enabled)
2. Read consensus.md into memory (used as pre-cycle snapshot for restore on failure)
3. Build the cycle prompt: PROMPT.md + runtime guardrails + agent roster + pre-injected human_directives.md content + pre-injected consensus content + cycle number and time
4. Invoke `claude -p <prompt> --permission-mode bypassPermissions --plugin-dir src/resources/loop-plugin` with a watchdog timeout
5. Validate consensus.md; on failure (or if consensus is unchanged), restore from the in-memory pre-cycle snapshot and count toward the circuit breaker
6. On success: write a read-only numbered snapshot (`auto-outputs/<name>/memory/consensus-step-NNNN.md`), finalize new files in `auto-outputs/<name>/docs/` as read-only, write logs
7. Post-iteration: `git add -A && git commit && git push` (if git_sync enabled)

### Consensus Validation & Recovery
- `src/consensus.py` validates that every required `## ` section heading exists in consensus.md (exact heading text, case-sensitive, any order) - a loop-level integrity check that catches an agent mangling or truncating the relay baton.
- Required sections: `## Last Updated`, `## Current Phase`, `## What We Did This Cycle`, `## Key Decisions`, `## Next Action`, `## Team State`, `## Open Questions`.
- human_directives.md is not validated by the loop (human-owned, free-form).
- On validation failure the loop restores consensus.md from the in-memory pre-cycle snapshot, logs the rejected version, and increments the consecutive-error counter. The circuit breaker exits the loop after five consecutive failures.
- An unchanged consensus after a cycle is treated as a failed cycle (no-op detection).

### Logging & Visibility
- Every cycle writes to `auto-outputs/<active>/logs/cycle-NNNN-<timestamp>/`: the full prompt sent to the orchestrator, the CLI's final output, and cycle metadata (exit code, cost, duration). See "Project Workspace Layout" for the per-file breakdown.
- `verbosity` flag in config.yaml: when verbose, the loop uses `--output-format stream-json` and persists the full transcript - including the orchestrator's Task-tool delegations to workers, which captures the per-agent prompts. The direction is maximum visibility into the loop from logs alone.

### Runtime Guardrails (enforced via prompt + loop)
- The cycle prompt instructs agents: write deliverables to `projects/<active>/`, write per-cycle by-product docs to `auto-outputs/<active>/docs/` (orchestrator only), never modify framework files (`loop.py`, `config.yaml`, `src/`, `.claude/`) or steering files other than `consensus.md` (which only the orchestrator writes), never run git push (the loop owns git sync), never write human_directives.md (human-owned, read-only to agents), never invoke the human-run skills (`/adapt`, `/retrospect`).
- The CLI runs from the repo root, so these restrictions are prompt-level, backed by the loop's restore of consensus from the pre-cycle in-memory snapshot.

### Consensus.md Relay Baton
- Single file per project at `steering/<name>/consensus.md`, injected into every cycle prompt and updated by the orchestrator at the end of the cycle.
- Carries the seven required sections (see [Consensus Validation & Recovery](#consensus-validation--recovery)): when it was last updated, the current phase, what this cycle did, key decisions, the next action, team state (in-flight work and blockers), and open questions for the human.
- **Agent-owned**: only the orchestrator writes it. Human steering lives in `human_directives.md` instead, so the two never collide and a corrupted consensus never loses human input.

### Human Directives File
- `steering/<name>/human_directives.md` is the human's steering channel. Agents read it every cycle but never write it.
- Sections: `## Standing Directives` (persistent rules, numbered D1, D2, ... for unambiguous reference), `## Cycle Overrides` (one-off instructions that supersede consensus `## Next Action`, numbered O1, O2, ...; the human removes them once satisfied), `## Answers` (responses to consensus.md's `## Open Questions`).
- Precedence: Cycle Overrides > Standing Directives > consensus `## Next Action`.
- The loop injects the file's content into the cycle prompt, marked read-only. Agents acknowledge the directive and override IDs (D1, O1, ...) they acted on in consensus.md's `## What We Did This Cycle`.
- In gated mode (`single_cycle: true`): run a cycle, edit human_directives.md, re-run.

### Dynamic Squad Assembly
- **Orchestrator-driven.** Not all agents run every iteration. The loop does not select the subset; it injects the full configured `squad` roster (config.yaml) into the cycle prompt, and the orchestrator chooses the relevant subset to delegate to via the Task tool (PROMPT.md). The loop stays domain-agnostic - the LLM judges task/phase relevance, not hardcoded phase->agent rules in core code.
- `config.yaml > squad` is the ceiling (which agents are available); the orchestrator picks from within it each cycle.
- A loop-driven `src/squad.py` was considered and rejected: it would couple the generic loop to domain-specific phase->agent mappings. Revisit only if deterministic, code-level subset control becomes a real need.

### Skill Library
- Reusable capabilities, defined as callable units rather than baked into agent prompts.
- Skills live in one of two homes depending on audience:
  - **`.claude/skills/`** - human-run skills (`/adapt` and `/retrospect`). Discovered by **both** interactive sessions and headless loop sessions (they share the repo cwd), so loop agents are explicitly forbidden from invoking them by the runtime guardrails `loop.py` appends to the cycle prompt. Invoked interactively as `/<name>`.
  - **`src/resources/loop-plugin/skills/`** - agent-applied skills, loaded **only** into headless loop sessions via the `loop-plugin` plugin (`loop.py` passes `claude -p --plugin-dir`). Invisible to interactive sessions; addressed namespaced as `loop-plugin:<name>`. This is the home for framework loop skills **and** the domain-convention skills `/adapt` generates.

### Adapt Skill (human-facing, pre-launch)
- `.claude/skills/adapt/` is a setup wizard run **by the human** in an interactive Claude Code session, *before* launching the loop on a new domain. It is not invoked by the loop or by agents.
- It interviews the user (domain, purpose, roles, phases, cadence) and generates customized agent files (`src/resources/loop-plugin/agents/`, delegated to as `loop-plugin:<role>`), a tailored PROMPT.md, domain-convention skills (`src/resources/loop-plugin/skills/`, applied by agents as `loop-plugin:<name>`), and starter steering files at `steering/<name>/` (`consensus.md` + `human_directives.md`).
- The loop detects an unadapted project (missing `steering/<active>/consensus.md`) and exits with instructions to run /adapt interactively.

### Git Sync
- **Single-repo model:** the framework and all project folders live in one repo - the deployment clone of this template. The loop commits and pushes this repo as a whole; there is no separate per-project repo and no external artifact sync.
- Off in the shipped `config.yaml` (`git_sync: false`, suited to gated runs); set `git_sync: true` to enable. If the key is removed, the loop treats it as on.
- Enforced in the loop, not in prompts (agents are additionally prompt-forbidden from running `git push`).
- Two commits per cycle: pre-cycle captures human edits made between cycles (e.g. `human_directives.md`), post-cycle captures agent artifacts.
- The sync set is governed by `.gitignore` - the ignore rules ARE the sync policy:
  - **Tracked (synced):** `steering/<name>/` (consensus.md + human_directives.md), `auto-outputs/<name>/docs/` (per-cycle by-products), `projects/<name>/` (deliverables). consensus.md's per-cycle commit history is the project's decision log.
  - **Ignored (local-only):** `auto-outputs/*/logs/` and `auto-outputs/*/memory/` - regenerable runtime artifacts. The `consensus-step-NNNN.md` snapshots are the fallback restore source and audit trail for `git_sync: false` operation.

## Configuration

`config.yaml` keys:

| Key | Meaning |
|---|---|
| `active_project` | Which `projects/<name>/` the loop operates on |
| `squad` | The roster of worker agents available to the orchestrator |
| `model` | Claude model id passed to the CLI |
| `single_cycle` | Run one cycle and exit (gated mode) vs. loop continuously |
| `git_sync` | Enable pre/post-cycle commit+push |
| `loop_interval_seconds` | Sleep between cycles in continuous mode |
| `cycle_timeout_seconds` | Watchdog timeout for a single cycle |
| `verbosity` | Persist the full stream-json transcript per cycle |
| `max_cycle_logs` | Retention cap for per-cycle log folders |

## Non-Goals

| Feature | Decision |
|---|---|
| Multi-provider LLM abstraction | Excluded - Claude only |
| Linux/Windows/WSL support | Excluded - macOS only |
| Artifact sync to external project tracking folder | Excluded - everything stays in the repo |
| Loop-driven (code-level) squad selection | Excluded - orchestrator-driven instead |

## License

[MIT](LICENSE)

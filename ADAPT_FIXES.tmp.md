# lean-llm-serve - post-/adapt fixes (handoff)

> TEMPORARY handoff doc (gitignored via `*.tmp.md`). Delete it once the fixes are committed.

## Context

The repo `lean-llm-serve` was adapted by `/adapt` (commit `153f48f`) to build **lean-llm-serve**. A review of that setup found the gaps below. Implement exactly these fixes. Do not change anything else.

Ground rules for this work:
- Follow the repo `CLAUDE.md` and the global style rules: no em dashes (use `-`), no spaces in file names.
- The `.gitignore` change only **adds** ignore rules. Never un-ignore anything.
- You are an interactive session, so editing `human_directives.md` is allowed for this task. The ban on editing it applies to loop agents only.
- Do not start the loop. Do not push.

Files in scope:
- `.gitignore`
- `steering/lean-llm-serve/human_directives.md`
- `src/resources/PROMPT.md`
- `src/resources/loop-plugin/agents/*.md` (all 7)
- `src/resources/loop-plugin/skills/quality-gate/SKILL.md`
- `src/resources/loop-plugin/skills/prd-format/SKILL.md`
- `src/resources/loop-plugin/skills/decision-record/SKILL.md`
- `steering/lean-llm-serve/consensus.md` (only the `Review ledger` line format, see Fix 4)

---

## Fix 1 - Keep heavy and generated files out of git

**Problem.** `git_sync` runs `git add -A` and pushes every cycle. Nothing ignores dependency folders, test caches or model weights. D7 allows model downloads up to 2 GB. If a weights file lands in the repo, it gets committed, GitHub rejects the push (100 MB file limit), and every push after that fails until the history is rewritten.

**1a. Append to `.gitignore`.** Add these at the end, after the env block:

```
# Dependency, build and cache dirs - never committed (git_sync stages everything)
node_modules/
venv/
projects/*/dist/
projects/*/build/
*.egg-info/
.pytest_cache/
.ruff_cache/
.mypy_cache/
.coverage
htmlcov/

# Model weights - never committed; they live outside the repo (D7)
*.gguf
*.safetensors
*.pt
*.pth
*.onnx
*.ckpt
```

Do not add a bare `models/` or `build/` pattern. The service code may have a `models/` package (for example, request schemas), and git would silently ignore it.

**1b. Amend D7 in `human_directives.md`.** Replace the D7 line with:

```
D7. Local tests must run on this Mac without a GPU (mock engine or a tiny model). Downloading any model weights over 2 GB needs my approval. Model weights never go inside this repo: use the engine's default cache (for example `~/.ollama`, `~/.cache/huggingface`) or `~/.cache/lean-llm-serve/models/`, configured through an env var listed in `.env.example`.
```

**1c. Add a large-file check to `quality-gate`.** Add item 11 to the protocol in `skills/quality-gate/SKILL.md`, and change the verdict line to "items 1-11":

```
11. **No large files:** `find projects/lean-llm-serve auto-outputs/lean-llm-serve/docs -type f -size +5M -not -path '*/.venv/*' -not -path '*/venv/*' -not -path '*/node_modules/*'` returns nothing. No model weights are in the repo.
```

---

## Fix 2 - Human approval gate for system-wide installs

**Problem.** Cycles run with `bypassPermissions`, and this Mac has `brew`, `node`, `uv`, `ollama` and `docker`. No directive stops an agent from installing or upgrading tools system-wide or changing global config.

**2a. Add D10 to `## Standing Directives` in `human_directives.md`**, right after D9:

```
D10. No system-wide changes on this Mac without my approval. Not allowed unless I approve it in `## Answers`: `brew install/upgrade/uninstall`, global package installs (`npm -g`, `pipx`, `uv tool install`, `pip` outside a project virtual environment), `curl | sh`-style installers, starting or registering background services or daemons, and editing shell profiles or global config (for example `git config --global`, anything under `~/.claude`). Allowed without approval: project-local environments inside `projects/lean-llm-serve/` (venv, node_modules), building and running Docker images and containers when Docker is already running, model downloads within D7, and running the project's own processes for tests and smoke checks (stopped before the cycle ends). System services are not allowed without approval (for example `brew services`, `launchctl`, a persistent `ollama serve`). If work needs a missing tool or a stopped service (for example the Docker daemon), raise it as an Open Question naming the exact command for me to run, and work on something else.
```

**2b. Mirror it in `PROMPT.md`.**
- Under `**Quality bar.**`, add the bullet: `- No system-wide installs, upgrades, services or global config changes (D10). Project-local environments only.`
- Under `**Escalate to `## Open Questions`...**`, add the bullet: `- any missing tool, system-wide install or stopped service (D10), with the exact command for the human to run.`

**2c. Add a rule to all 7 agent files**, in each `## Rules` list:

```
- No system-wide installs, upgrades, background services or global config changes (D10). If you need a tool or service that isn't available, report it as a blocker with the exact command the human should run, and continue with other work.
```

In `backend-engineer.md`, this replaces the existing bullet "Use a project-local virtual environment ... Never install into system interpreters." Keep the project-local part: "Use a project-local virtual environment or package manager setup inside `projects/lean-llm-serve/`."

---

## Fix 3 - Make the secret scan actually catch secrets

**Problem.**
- The `quality-gate` secret-scan regex is case-sensitive. Tested: it misses `ANTHROPIC_API_KEY=sk-...` and `HF_TOKEN=...`.
- It only scans `projects/lean-llm-serve/`. By-product docs in `auto-outputs/lean-llm-serve/docs/` are also committed and pushed, and they are not scanned.
- The qa-reviewer only runs in cycles that change code. Define cycles, where agents read the reference repos, are never scanned.

**Pre-check already done (by the reviewer, before this handoff).** Both scans below were run over the whole working tree and the full git history. Result: **clean**. No token-shaped strings, no `.env`/key/credential files tracked or ever committed. The case-insensitive keyword scan's only hits are false positives in `loop.py:590-599` (a variable named `token`). No cleanup is needed.

**3a. Replace item 3 in `skills/quality-gate/SKILL.md`** with the following (commands run from the repo root):

````
3. **Secret scan clean.** Run both, from the repo root:
   ```
   grep -rniEI '(api[_-]?key|secret|token|passw(or)?d|BEGIN [A-Z ]*PRIVATE KEY)\s*[:=]' --exclude-dir={.git,node_modules,.venv,venv} projects/lean-llm-serve auto-outputs/lean-llm-serve/docs
   grep -rnEI '(sk-ant-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|hf_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|xox[baprs]-[A-Za-z0-9-]{10,})' --exclude-dir={.git,node_modules,.venv,venv} projects/lean-llm-serve auto-outputs/lean-llm-serve/docs
   ```
   The first is case-insensitive and noisy. Review every hit: only variable names, placeholders and `.env.example` keys with empty values are allowed. The second must return nothing. No `.env` file (other than `.env.example`) is in the tree.
````

Also update the line "Run every item from `projects/lean-llm-serve/`" so it says item 3 runs from the repo root.

**3b. Add an every-cycle check for the orchestrator in `PROMPT.md`.** Insert this as the last paragraph of section `### 4. Synthesize` (it applies after this cycle's by-product docs are written):

```
After writing this cycle's by-product docs and before updating consensus, run the token-shape scan (the second command in `loop-plugin:quality-gate` item 3) over `projects/lean-llm-serve`, `auto-outputs/lean-llm-serve/docs` and `steering/lean-llm-serve/consensus.md`, and scan your new consensus text the same way before saving it. If it finds anything, replace the value with `<redacted>` and note the redaction in `## What We Did This Cycle`. Never copy credential values from any file, including the reference repos, into a deliverable, a by-product doc or consensus.
```

---

## Fix 4 - Make the dispute escalation (AP2/AP4) unambiguous

**Problem.**

(a) AP4 blocks the loop when "the same dispute is still open after two cycles in a row". But AP2 sends unresolved disputes to the human as Open Questions, and they then stay unresolved until the human answers. The rules don't say whether a dispute that is already with the human counts as "open". If it does, any escalated dispute blocks the whole loop after two cycles. In Build, that contradicts AP3 ("keep working on the parts that aren't affected").

(b) The "2 review rounds before Gate 1" cap doesn't say what happens after the human sends feedback instead of approving. Either reviewers get no more rounds, or the counter resets and the PM and architect can ping-pong again.

**Intent.** AP4 exists to catch agents arguing among themselves without escalating. Once a dispute is escalated to the human, it is the human's to decide. It blocks the loop only if no other work can proceed, which is the normal `block` rule. After human feedback, a short, bounded re-review is fine.

**4a. Rewrite AP2 and AP4 in `PROMPT.md`** as:

```
- **AP2 - Review round caps.** Before an artifact's first gate submission: at most 2 review rounds. After the human sends feedback instead of approving: the owner revises, and reviewers get at most 1 round on the revised version, commenting only on the sections that changed. Then the artifact goes back to its gate. Whenever a cap is reached, every unresolved disagreement is escalated: it becomes an Open Question stating both positions, and the artifact goes to its gate anyway.
- **AP4 - Review ledger and escalation.** Keep the `Review ledger` line in `## Team State` current: artifact version, review round against its cap, and each dispute with ID, state and the cycle it was first raised. A dispute is in one of three states: `arguing` (agents still exchanging positions), `escalated` (sent to the human as an Open Question with both positions) or `closed` (resolved by the owner or answered by the human). The two-cycle trigger applies only to `arguing` disputes: if a dispute is still `arguing` two cycles in a row, escalate it now, and if it was already escalated once and agents re-open it, end the cycle with `## Loop Signal: block - PM/architect dispute: <topic>`. A new version number does not count as progress. An `escalated` dispute never triggers AP4 by itself. Agents keep working on everything it does not affect, and the loop blocks for it only when no other work can proceed.
```

**4b. Update the `Review ledger` format** in the `**Team State structure.**` block of `PROMPT.md`:

```
Review ledger: PRD v<N> (<status>) | review round <r>/<cap: 2 before first submission, 1 after feedback> | disputes: <ID: topic (arguing|escalated|closed, since cycle N)>, ... or none
```

In `steering/lean-llm-serve/consensus.md`, change the starter line to:

```
Review ledger: PRD v0 (not drafted) | review round 0/2 | disputes: none
```

**4c. Apply the same rules in the skills.**
- `skills/prd-format/SKILL.md`, Review Protocol rule 4: replace it with the AP2 text above, written in terms of the PRD and Gate 1. In section 15's template line, add the state: `<D-n: topic; state (arguing|escalated|closed); PM position; reviewer position; first raised in cycle N. Or "(none)">`.
- `skills/decision-record/SKILL.md`, the "Review protocol" rule: change "at most 2 review rounds per ADR" to match AP2 (2 rounds before the first Gate 2 submission, and 1 round on changed sections after human feedback). Add the same `state` field to the "Disputed - for Human Decision" template line.

---

## Fix 5 - Run the PM and architect on Opus

The PM and architect write the PRD and ADRs that the human approves at the gates. Change the frontmatter in both files from `model: inherit` to `model: opus`:
- `src/resources/loop-plugin/agents/product-manager.md`
- `src/resources/loop-plugin/agents/architect.md`

Leave the other 5 agents on `inherit` and `config.yaml` `model` unchanged.

---

## Refinements added by the implementing session (approved by the human)

- **R1 (Fix 3a):** the token-shape pattern `sk-[A-Za-z0-9]{20,}` missed OpenAI project keys (`sk-proj-...`, tested). Widened to `sk-[A-Za-z0-9_-]{20,}`.
- **R2 (Fix 3b):** the every-cycle scan runs after the by-product docs are written, and also covers `steering/lean-llm-serve/consensus.md` (agent-written, pushed by git_sync).
- **R3 (Fix 2a):** D10 says explicitly that running the project's own processes for tests and smoke checks is allowed, and that system services are not. This avoids a conflict with quality-gate item 4.
- **R4 (Fix 1c):** the large-file `find` also skips `venv/`, matching the new `.gitignore`.

---

## Explicitly NOT in scope (decided by the human)

- `cycle_timeout_seconds` stays 1800.
- `## Answers` is cleared by the human between interventions. No "answers processed" tracking.
- Docker daemon not running: no change. The infra-engineer raises it as a blocker when needed (D10 covers how).
- gcloud logout, removing the DebatingAgents `.env` and the secret pre-scan were done by the human and the reviewer.

---

## Verify, then commit

1. `.venv/bin/python -m unittest discover -s tests` passes (28 tests).
2. The plugin check passes: `.venv/bin/python -c "from pathlib import Path; from src import plugin_check; print(plugin_check.check_plugin(Path('src/resources/loop-plugin')) or 'OK')"` prints `OK`.
3. `steering/lean-llm-serve/consensus.md` still has all 7 required sections.
4. `grep -rn "—" .gitignore steering/ src/resources/` returns nothing (no em dashes).
5. `git check-ignore -v projects/lean-llm-serve/x.gguf projects/lean-llm-serve/node_modules/a` shows both ignored, and `git status` shows no previously tracked file going missing.
6. Commit everything in one commit, for example "Harden lean-llm-serve setup: ignores, D10 installs gate, secret scan, dispute states, Opus for PM/architect". Do not push. Delete this file after committing.

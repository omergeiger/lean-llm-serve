---
name: quality-gate
description: The test and safety gate for lean-llm-serve. The qa-reviewer runs it after any cycle that changes code and before any phase advances (Build, Harden, Release-ready); engineers may run it on their own work before reporting.
---

# quality-gate - Test and Safety Gate

This is the fixed checklist that decides whether work is "done". It protects local-only safety, secret hygiene and PRD coverage from drifting across cycles.

## Protocol

Run every item from `projects/lean-llm-serve/`, except item 3, which runs from the repo root. Record the exact command and result line for each. An item you did not run counts as FAIL.

1. **Tests pass:** run the full unit and integration suite, with zero failures. Use the commands the stack ADR sets, documented in `docs/operator-guide.md`.
2. **Lint and format clean:** use the linter or formatter the stack ADR sets, with zero errors.
3. **Secret scan clean.** Run both, from the repo root:
   ```
   grep -rniEI '(api[_-]?key|secret|token|passw(or)?d|BEGIN [A-Z ]*PRIVATE KEY)\s*[:=]' --exclude-dir={.git,node_modules,.venv,venv} projects/lean-llm-serve auto-outputs/lean-llm-serve/docs
   grep -rnEI '(sk-ant-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|hf_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|xox[baprs]-[A-Za-z0-9-]{10,})' --exclude-dir={.git,node_modules,.venv,venv} projects/lean-llm-serve auto-outputs/lean-llm-serve/docs
   ```
   The first is case-insensitive and noisy. Review every hit: only variable names, placeholders and `.env.example` keys with empty values are allowed. The second must return nothing. No `.env` file (other than `.env.example`) is in the tree.
4. **Local smoke test:** start the service against the mock engine and send at least one request per public endpoint. The responses must match `docs/api.md`. Shut the service down afterwards.
5. **No cloud mutation:** no code, script or doc step that the agents run calls a cloud CLI or API with credentials, or applies IaC. `deploy/` may contain IaC, but only `RUNBOOK.md` steps (human-run) apply it.
6. **Open-weight only:** no call path to a closed-model API exists in `src/`.
7. **Docs in sync:** every change to the API, config or behavior is reflected in `docs/api.md`, `docs/operator-guide.md` and `.env.example`.
8. **PRD coverage:** every in-scope FR-n and NFR-n in the approved PRD maps to a test or a documented check. List any gaps.
9. **Leanness:** a `loop-plugin:leanness-rubric` score with no item at 0, unless an accepted ADR justifies it.
10. **No M2 creep:** no memory, tool-call, MCP or multi-agent functionality has been implemented beyond the extension points that accepted ADRs named.
11. **No large files:** `find projects/lean-llm-serve auto-outputs/lean-llm-serve/docs -type f -size +5M -not -path '*/.venv/*' -not -path '*/venv/*' -not -path '*/node_modules/*'` returns nothing. No model weights are in the repo.

## Verdict

- **PASS** only if items 1-11 all pass.
- Phase advance needs PASS together with the phase criteria in the cycle prompt.
- Report the result as a table of item, PASS/FAIL, and the command and result. Then give **ADVANCE** or **HOLD** with reasons.

## When to Apply

- **qa-reviewer:** after every cycle that changes code, and before any phase advance.
- **engineers:** optionally, before reporting work as complete, to catch failures early.
- **orchestrator:** never advance Build, Harden or Release-ready without a PASS from the qa-reviewer in the same cycle or the cycle before.

# Backend-engineer turn, cycle 27

- Added tests/replay (common.py plus debate, audit, tutor shapes; 9 tests) on the mock engine with a fake clock.
- Added tests/smoke.sh (real server on loopback, test mode, trap cleanup); ran OK, nothing left running.
- RUNBOOK first-deploy step 8: llama-bench, end-to-end tokens/s, cold-start timing.
- Docker was running: `docker build -f deploy/Dockerfile -t lean-llm-serve:local .` succeeded (212MB). Not pushed.
- `.venv/bin/python -m pytest -q`: 498 passed in 4.56s. `.venv/bin/ruff check .`: All checks passed!
- Assumed: smoke at tests/smoke.sh; P1 fairness is a one-running-per-key cap, not round-robin; llama-bench may be skipped if memory is tight.
- No new dependencies.

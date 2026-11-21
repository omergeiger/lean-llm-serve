# QA-reviewer: step 10 gate
- `.venv/bin/python -m pytest -q` -> 488 passed in 4.18s; `.venv/bin/ruff check .` -> All checks passed!
- Token-shape scan clean; mock smoke over selfsigned TLS OK (healthz 200, plain HTTP refused, chat 200); ip-acme without files exits rc=2; stopped afterwards.
- Leanness 12/12. Step 10 ADVANCE. Full gate FAIL only for docs api.md and operator-guide.md (step 13).
- Infra note: confirm openssl in container image if selfsigned is to work there.
- Stray process PID 26473 on 18443 (from the engineer's smoke run) was killed by the orchestrator.

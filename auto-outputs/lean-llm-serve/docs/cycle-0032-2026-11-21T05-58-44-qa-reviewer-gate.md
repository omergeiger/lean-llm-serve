# QA-reviewer: gate cycle 32
- `.venv/bin/pytest -q` -> 521 passed, 1 deselected in 13.35s
- `-m load` -> 3 passed, 519 deselected in 22.96s
- ruff check -> All checks passed!; ruff format --check -> 104 files already formatted
- `bash tests/smoke.sh` -> smoke OK; no leftover project processes
- Items 1-11 PASS, leanness 12/12, ADVANCE.
- Minor: RUNBOOK 13 "never upgrade to paid" vs step 2 idle-reclaim option; reword.

# Backend-engineer: Scheduler.close() test and onboarding note (cycle 33)
- Added test_close_fails_both_tiers_with_503_retry_after_30_and_leaks_no_tasks in tests/unit/test_scheduler.py (3 waiters, 503 queue_wait_timeout, Retry-After 30, no leaked tasks, second close returns 0). src/ unchanged.
- docs/onboarding.md: queue_wait_timeout row notes it also occurs on service restart.
- pytest -q: 522 passed, 1 deselected in 13.37s; ruff check clean; ruff format --check 104 files formatted.

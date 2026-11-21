# Backend-engineer turn - H1 and H2 (cycle 29)
H1: ruff format run once over src/ and tests/ (formatting only); ADR-0005 note added.
H2: test_fr18_p0_burst_never_interrupts_running_requests in tests/unit/test_scheduler.py; new tests/unit/test_repo_hygiene.py (FR-30 weights/cache path, NFR-13 .env and token shapes, planted-fixture self-test).
Results: pytest -q -> 505 passed in 4.77s; ruff check . -> All checks passed!; ruff format --check . -> 99 files already formatted. No new dependencies.

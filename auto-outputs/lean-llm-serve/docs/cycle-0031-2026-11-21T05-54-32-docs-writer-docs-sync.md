# Docs-writer turn: close the docs-in-sync gap

- Added to docs/api.md: Restarts section (SIGTERM gives queued requests 503 queue_wait_timeout, retry-after 30; running requests drain; hard crash gives a retriable client connection error), output nesting cap 16 (502 structured_output_failed), schema nesting cap 64.
- Added to docs/operator-guide.md: load-test instructions (`pytest -m load`, slow sustained test, LLS_LOAD_SECONDS), Stopping and restarting, Structured-output limits, What invited users are told.
- onboarding.md and design.md section 4 already correct; no change.
- Verified against scheduler.py, __main__.py, structured.py, pyproject.toml, tests/load. No blockers.

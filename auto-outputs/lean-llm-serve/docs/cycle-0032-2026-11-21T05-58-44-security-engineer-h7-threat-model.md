# Security-engineer: H7
- threat-model.md updated: R17 (low), H3-2, H3-8, R39 closed, T18, R4 (SIGTERM), T16 (SIGKILL reservations), new section 15.
- AD-64 decision: proxy_headers=False set in __main__.py (no proxy fronts uvicorn; failed-auth throttle keys on peer address). New tests/unit/test_main_config.py. A future proxy needs a new ADR and guard.py revisit.
- RUNBOOK 13 reviewed: no secrets. Suggested sentence on no stage emails after a cap raise (R38) - pending infra edit.

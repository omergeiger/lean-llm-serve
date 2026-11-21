# Backend-engineer: step 9 budget email alerts
- New alerts.py (Alerts, SmtpSender stdlib STARTTLS/SSL verifying, MockSender, build_message), migration 6 alerts table keyed (month, stage), cost.py records stage plus alert rows in one transaction, config address validation, admin socket alerts_test, `lls alerts status|test`, /admin/usage alerts block, 35 new tests.
- Result: `.venv/bin/python -m pytest -q` -> 471 passed; ruff clean. No new deps.
- Assumed: multi-stage jump sends one email for highest, lower stages stored as covered; rows recorded even when alerts off; retry delay not persisted, restart retries immediately (4 attempts total); attempt deadline 3*SMTP_TIMEOUT_S; password file read at startup only for smtp sender, group/other-readable refused.
- Open: past-month unsent rows not resumed; design.md address rule stale; docs in step 13.

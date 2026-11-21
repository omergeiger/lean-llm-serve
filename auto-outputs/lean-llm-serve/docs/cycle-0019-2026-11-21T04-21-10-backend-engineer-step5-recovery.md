# Backend-engineer: step 5 recovery (O4)
Verified the cycle 12 partial work (wakes table, wake limits, idle-touch rule, wake_started event, per-key GPU-seconds) against build-plan step 5 and its tests. Added: `requests` metadata table (migration 3), `WakeLedger.record_request/report`, admin-only `/admin/usage` (api/admin.py), `lls usage`, 4 integration tests. Results: 316 passed, ruff clean. No new dependencies.
Assumed: admin = P0 key; requests.status ok/error/client_gone; no row for failed-auth requests; UTC day boundaries; requests retention sweep deferred to step 7.

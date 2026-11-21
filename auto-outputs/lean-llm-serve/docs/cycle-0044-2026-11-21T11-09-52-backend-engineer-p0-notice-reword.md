# Backend-engineer: P0 notice reword (O7 step 3, code)
- Changed only ui/static/errors.mjs (p0Text) and tests/ui/errors.test.mjs.
- New text: admin key, messages and answers stored by the service; answers the service finished are stored for N days (server-provided P0 days), even if the connection dropped; an automatic retry may store a second copy. Fallback "the operator's retention period (30 days by default)".
- Tests: `node --test "tests/ui/*.test.mjs"` tests 93, pass 93, fail 0. `.venv/bin/python -m pytest tests/unit/test_ui_js.py` 2 passed.
- No new dependency.

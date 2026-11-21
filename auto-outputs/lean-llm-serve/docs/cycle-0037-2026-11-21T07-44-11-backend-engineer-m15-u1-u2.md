# Backend-engineer turn, cycle 37
- U1: ui/serve.py fixed 11-file list under /chat, security headers, retention placeholder filled at startup, UI_ENABLED (default on), x-lls-tier on GET /v1/models.
- U2: pure JS modules (sse, errors, retry, trim, markdown, conversation) plus 86 Node tests run from pytest.
- Deviation: node --test needs the glob "tests/ui/*.test.mjs" on Node v25.8.1.
- Results: pytest 563 passed, 1 deselected; ruff check and format clean; node 86/86 pass. No new dependency.

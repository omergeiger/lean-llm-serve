# Security review of U1/U2 (cycle 38)
- No blocking findings. Serving (fixed 11-file list, CSP, headers, UI_ENABLED, x-lls-tier) and markdown.mjs/retry.mjs/conversation.mjs hold against ADR-0008/0009 and R-S-1..13.
- Non-blocking: retry hint unbounded (clamped later in U3); odd-char hosts become links (harmless, no string sinks); data-p0-days visible (accepted); test_ui_assets.py to come.
- Added tests/ui/markdown_invariants.test.mjs (fuzz + scheme tricks) and threat-model section 17.
- node 88/88; test_ui_js + test_ui_static 34 passed.
- Open: U3 (app.mjs, api.mjs) review once built.

# Docs-writer turn - step 13 docs
- Wrote docs/api.md, operator-guide.md, onboarding.md, traceability.md and a project README.md.
- Gaps found (code wins in docs): FR-33 session_id validated but not stored; revoke refusal 30 s (PRD allows 60 s); non-404 framework errors map to 400 invalid_request; max_tokens over cap is 400 not 413; quota override 0 means none allowed.
- Untested requirements marked in traceability: FR-4, FR-18, FR-19, FR-30, FR-32, NFR-2, NFR-5, NFR-10, NFR-12, NFR-13, SM-1, SM-2.

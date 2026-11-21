# Backend-engineer turn: H8 (AD-60 part 2)

- structured.py: reject_ref_hazards and MAX_REFS = 8; refuses $dynamicRef, $recursiveRef, more than 8 $ref, cyclic local $ref (including root `#`) as unsupported_feature. validate.py calls it after reject_regex_keywords.
- Extra: non-JSON-pointer $ref (for example `#name` via $anchor) also refused, because the cycle check cannot follow it. Documented in api.md.
- New tests/unit/test_structured_refs.py (cycles, mutual cycle, dynamic/recursive, 9 refs, anchor, passing 7-ref case).
- Result: 520 passed, 1 deselected; ruff clean; no new dependencies.
- proxy_headers=False skipped: uvicorn trusts forwarded headers only from 127.0.0.1 by default; changing it could break a future loopback TLS/proxy setup. Needs architect or security decision.

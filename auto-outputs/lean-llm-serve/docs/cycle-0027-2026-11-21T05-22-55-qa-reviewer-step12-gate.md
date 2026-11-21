# QA-reviewer turn, cycle 27

- `.venv/bin/python -m pytest -q`: 498 passed in 4.52s; `pytest -q tests/replay`: 9 passed in 0.12s.
- `.venv/bin/ruff check .`: All checks passed!
- Token-shape scan: no hits. `bash tests/smoke.sh`: smoke OK, no leftover processes.
- Leanness 12/12. Replay tests verified non-vacuous (ordering, per-key cap, quota exactness, no leaks).
- Step 12 ADVANCE. Gate items 4 and 7 (docs comparison, docs in sync) deferred to step 13: api.md and operator-guide.md do not exist yet.
- Gaps: build-plan section 8 says scripts/smoke.sh but the file is tests/smoke.sh; renew.sh vs the ADR note not cross-checked; NFR-3/NFR-4 unmeasured (human-run on RunPod).

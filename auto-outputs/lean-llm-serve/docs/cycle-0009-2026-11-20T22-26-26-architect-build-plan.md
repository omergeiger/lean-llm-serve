# Architect turn - build plan (cycle 9)
- Wrote projects/lean-llm-serve/docs/build-plan.md (13 steps, module layout, S22-S26 folded in). design.md header marks Gate 2 approved; ADRs unchanged.
- Assumed decisions AD-1..AD-8 (src layout, exact pins, no async pytest plugin, test-only AUTH_MODE, streaming in step 1, DEPLOYMENT_ID regex, wake counts from wakes table, argparse CLI).
- Note: design.md section 4 `usage_daily.wakes` is stale vs AD-7; fix at Harden refresh.
- Next: cycle 10 store/auth/limits; cycle 11 wake/idle host + usage + P1 wake limits.

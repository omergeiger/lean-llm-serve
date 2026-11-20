# Backend-engineer, cycle 11: engine adapter and host control (steps 3-4)

- Built llama.cpp adapter, EngineHost protocol, HostController (single-flight wake, adopt-after-ambiguous-create, idle/uptime, drain, reconcile), MockHost, StaticHost, RunPodHost (mock-transport tests only), /readyz, ENGINE_API_KEY_FILE.
- Schema `pattern`/`patternProperties` refused (unsupported_feature); depth cap 64.
- ruff 0.17.6 dev-only added; `ruff check .` clean.
- Tests: `.venv/bin/python -m pytest -q` -> 282 passed (before security fixes).
- Open: RunPod/llama-server field names unverified against live docs; `lls engine wake/sleep/status` not wired (needs admin socket); P1 limits and wakes table in step 5; admit() touches idle for P1 (step 5 fix).
- Assumed decisions: see consensus AD-18 to AD-24.

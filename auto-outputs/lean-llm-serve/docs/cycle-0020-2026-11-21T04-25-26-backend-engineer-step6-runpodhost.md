# Backend-engineer: step 6 RunPodHost hardening
- RunPodHost moved from REST v1 to v2 (v1 retired 2026-11-15 per RunPod docs): create body fields, per-GPU fallback in create(), `cost` rate, `status`, paginated list (max 10 pages). ERROR/unknown status maps to starting, never gone.
- lifecycle._check_rate fails closed: unknown rate aborts the wake and terminates the pod.
- Tests ported/extended (terminate idempotence, unknown rate, pagination, bad pod id, no secrets in logs). pytest: 336 passed in 1.12s; ruff: All checks passed!
- llama-server adapter unchanged. Field names and date recorded in docs/build-plan.md section 6.
- Open first-deploy checks (human): pod id charset, volume pins data center, `cost` is hourly rate, proxy URL format, stream_options.include_usage.

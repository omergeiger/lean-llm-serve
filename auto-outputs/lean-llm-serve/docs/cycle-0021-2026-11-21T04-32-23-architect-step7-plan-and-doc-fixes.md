# Architect turn - cycle 21
- Fixed stale RunPod v1 names in threat-model R18 and line ~126 (now REST v2, first-deploy checks).
- build-plan step 8 and design 7.1: unknown pod rate fails closed (wake aborted, pod terminated); ENGINE_MAX_USD_H only charges seconds of an aborted pod.
- New build-plan section 7: step 7 scope (migration 4 content table, tier config, sweeper, `lls content`, tests). design.md section 4 requests/content rows updated.
- Proposed AD-32 (P1 content_days fixed 0), AD-33 (content only for successful requests, lookup by chatcmpl id), AD-34 (sweeper only deleter, replaces AD-26 daily prune).

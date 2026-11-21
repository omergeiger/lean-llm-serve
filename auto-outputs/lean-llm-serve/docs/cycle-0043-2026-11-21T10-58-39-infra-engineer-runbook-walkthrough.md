# Infra-engineer: RUNBOOK doc walk-through (O7 step 1)

Walked deploy/RUNBOOK.md against code, deploy files, .env.example and operator guide. Docs-only fixes: secrets chown/chmod inside sudo sh -c, step 5 path base and lowercase GHCR owner, step 6 model-file rules, clone deploy-key note, extra .env variables, keys export -T, WAKE_TIMEOUT_S ordering, llama-bench path, cross-references, cost checklist, state-loss recovery (lls budget set with balance plus 1.75; keys must be reissued), hashes.sh cwd. Operator guide: uv fallback, curl -k, keys export -T. .env.example: WAKE_TIMEOUT_S comment.

Deploy-file problems raised as Open Questions (no deploy file edited): OQ-A env_file passes compose-only vars (warning only), OQ-B target .env.example lacks WAKE_TIMEOUT_S/UI_ENABLED/P1_MAX_SLOTS, OQ-C renew.sh lacks -T, OQ-D runpod-engine Dockerfile header comment, OQ-E threat-model T30 says no key reissue but no import command exists.
Record: docs/deploy-rehearsal.md.

# Infra-engineer, cycle 26: step 11 targets and RUNBOOK

- Wrote deploy/targets/oci-a1-gateway (production compose, one-shot certbot pinned by digest, renew.sh, deploy-hook.sh, .env.example), deploy/targets/runpod-engine (Dockerfile wrapper, entrypoint.sh with sha256 check, llama.cpp flags), deploy/RUNBOOK.md.
- Local checks: docker compose config passes, deploy hook ran in pinned certbot image, llama-server flags confirmed on arm64. Engine wrapper and gateway images not built. Nothing left running.
- Open: engine wrapper needs a public registry; LE shortlived profile unconfirmed; model repo/file/hash blank for the human; cron used instead of a systemd timer.

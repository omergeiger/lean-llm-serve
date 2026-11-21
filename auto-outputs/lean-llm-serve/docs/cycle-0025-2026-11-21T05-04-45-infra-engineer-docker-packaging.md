# Infra-engineer, cycle 25: step 11 Docker packaging
- Built deploy/Dockerfile (python:3.12-slim pinned by digest, multi-stage, uid 10001, pip --require-hashes, openssl present, read-only friendly), deploy/compose.yaml (mock engine, loopback publish, hardened), deploy/hashes.sh, requirements-hashed.txt (15 packages, x86_64 + aarch64), .dockerignore allow-list, .env.example comment block.
- Local run: /healthz 200, /readyz 200, chat completion 200, no key 401. Image 212MB. Everything stopped and removed.
- Not done: deploy/targets/oci-a1-gateway, deploy/targets/runpod-engine, deploy/RUNBOOK.md (rest of step 11). Leanness L2 2, L3 2, L5 2.

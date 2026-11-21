# Engine image for the RunPod pod: the upstream llama.cpp CUDA server plus a start script that checks the model hash.
# No weights, no keys, no secrets in the image (D6, D7). The gateway passes ENGINE_KEY (random per wake), MODEL_SHA256,
# MODEL_HF_REPO and MODEL_FILE as pod env, and mounts the network volume at /workspace.
# Build and publish (human-run, RUNBOOK.md):  docker buildx build --platform linux/amd64 -f deploy/targets/runpod-engine/Dockerfile ...
# Base: ghcr.io/ggml-org/llama.cpp:server-cuda, multi-arch index digest checked 2026-11-21 (RunPod pods are amd64).
# The tag moves; the digest does not. Bump: RUNBOOK "Bump an image digest", then re-run the first-deploy checks.
FROM ghcr.io/ggml-org/llama.cpp@sha256:ae96e52f8b2106ea82bad786ee2d08bb9b0a8c93403df9c27ae1bf065a118089
# curl and sha256sum (coreutils) are already in the base image; fail the build if that ever changes.
RUN command -v curl >/dev/null && command -v sha256sum >/dev/null
COPY entrypoint.sh /usr/local/bin/lls-engine-start
RUN chmod 0755 /usr/local/bin/lls-engine-start
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/lls-engine-start"]

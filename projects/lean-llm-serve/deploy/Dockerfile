# Gateway image: Python 3.12 slim, multi-stage, non-root, read-only-friendly. No secrets, no model weights (D6, D7).
# Build from the project root:  docker build -f deploy/Dockerfile -t lean-llm-serve:local .
# Base: python:3.12-slim (Debian 13 trixie), multi-arch index digest, pulled and verified 2026-11-21.
# To bump it: docker pull python:3.12-slim, copy the printed Digest here, rebuild, rerun the smoke check (RUNBOOK).
# hashes.sh pins the same digest; bump both together.
ARG PYTHON_IMAGE=python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

FROM ${PYTHON_IMAGE} AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /opt/venv
COPY requirements-hashed.txt /tmp/requirements-hashed.txt
# --require-hashes: every wheel (and nothing else) must match a recorded sha256; --only-binary: no build-time code runs.
RUN /opt/venv/bin/pip install --require-hashes --only-binary=:all: --no-deps -r /tmp/requirements-hashed.txt \
    && /opt/venv/bin/pip uninstall -y pip \
    && find /opt/venv -name '__pycache__' -prune -exec rm -rf {} +
COPY src/lean_llm_serve /app/lean_llm_serve
# Precompile so the read-only root filesystem never needs to write bytecode.
RUN chmod -R a+rX,go-w /app && python -m compileall -q /app/lean_llm_serve

FROM ${PYTHON_IMAGE}
# The base image already ships the openssl CLI (needed by TLS_MODE=selfsigned); fail the build if that ever changes.
RUN command -v openssl >/dev/null \
    && groupadd --system --gid 10001 lls \
    && useradd --system --uid 10001 --gid lls --no-create-home --shell /usr/sbin/nologin lls \
    && install -d -o lls -g lls -m 0700 /var/lib/lean-llm-serve \
    && printf '#!/bin/sh\nexec python -m lean_llm_serve.cli "$@"\n' > /usr/local/bin/lls \
    && chmod 0755 /usr/local/bin/lls
COPY --from=build /opt/venv /opt/venv
COPY --from=build /app/lean_llm_serve /app/lean_llm_serve
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/var/lib/lean-llm-serve
# LISTEN_HOST is deliberately NOT set here: the service default is 127.0.0.1 (unreachable from a published port, fail closed).
# The operator opts in with LISTEN_HOST=0.0.0.0 and publishes the port on a specific host address (see compose.yaml).
USER 10001:10001
WORKDIR /var/lib/lean-llm-serve
VOLUME /var/lib/lean-llm-serve
EXPOSE 8000
# Needs DEPLOYMENT_ID and a TLS mode at run time (config refuses otherwise). Writes only to DATA_DIR and /tmp.
ENTRYPOINT ["python", "-m", "lean_llm_serve"]

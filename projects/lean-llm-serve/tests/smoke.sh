#!/usr/bin/env bash
# Live-server smoke test (build step 12): real uvicorn on loopback with the mock engine, a few chat requests,
# then the server is stopped by a trap, so nothing is left running. No network beyond 127.0.0.1, no weights.
# Usage: tests/smoke.sh   (from anywhere; uses projects/lean-llm-serve/.venv)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
DATA="$(mktemp -d "${TMPDIR:-/tmp}/lls-smoke.XXXXXX")"
LOG="$DATA/server.log"
PID=""

cleanup() {
  if [[ -n "$PID" ]] && kill -0 "$PID" 2>/dev/null; then
    kill "$PID" 2>/dev/null || true
    for _ in $(seq 1 50); do kill -0 "$PID" 2>/dev/null || break; sleep 0.1; done
    kill -9 "$PID" 2>/dev/null || true
  fi
  rm -rf "$DATA"
}
trap cleanup EXIT INT TERM

PORT="$("$PY" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')"
BASE="http://127.0.0.1:$PORT"

# Test mode only: mock engine and the p0:/p1: test keys (refused unless LLS_TEST_MODE=1). No secrets involved.
LLS_TEST_MODE=1 ENGINE_HOST=mock ALERT_SENDER=mock AUTH_MODE=test DEPLOYMENT_ID=smoke TLS_MODE=off \
  LISTEN_HOST=127.0.0.1 LISTEN_PORT="$PORT" DATA_DIR="$DATA" \
  "$PY" -m lean_llm_serve >"$LOG" 2>&1 &
PID=$!

for _ in $(seq 1 100); do
  curl -fsS "$BASE/healthz" >/dev/null 2>&1 && break
  kill -0 "$PID" 2>/dev/null || { echo "smoke: server exited early"; cat "$LOG"; exit 1; }
  sleep 0.1
done
curl -fsS "$BASE/healthz" >/dev/null || { echo "smoke: server not healthy"; cat "$LOG"; exit 1; }

fail() { echo "smoke FAIL: $1"; exit 1; }
BODY='{"messages":[{"role":"user","content":"hello there"}],"max_tokens":16}'

# 1. P0 JSON request.
OUT="$(curl -fsS -H 'Authorization: Bearer p0:admin' -H 'Content-Type: application/json' -d "$BODY" "$BASE/v1/chat/completions")"
echo "$OUT" | "$PY" -c 'import json,sys; d=json.load(sys.stdin); assert d["choices"][0]["message"]["content"] and d["usage"]["total_tokens"]>0' \
  || fail "P0 JSON response"

# 2. P1 streamed request ends with [DONE].
OUT="$(curl -fsS -H 'Authorization: Bearer p1:guest' -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"hi"}],"max_tokens":16,"stream":true}' "$BASE/v1/chat/completions")"
echo "$OUT" | grep -q 'data: \[DONE\]' || fail "SSE stream did not end with [DONE]"

# 3. Missing key is refused (401), not served.
CODE="$(curl -sS -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d "$BODY" "$BASE/v1/chat/completions")"
[[ "$CODE" == "401" ]] || fail "unauthenticated request returned $CODE"

# 4. Models list.
MODELS="$(curl -fsS -H 'Authorization: Bearer p1:guest' "$BASE/v1/models")"  # read fully first: `curl | grep -q` races under pipefail
echo "$MODELS" | grep -q '"data"' || fail "/v1/models"

# 5. Chat UI page (M1.5): served with the CSP header, and the tier header on /v1/models.
HDRS="$(curl -fsS -D - -o /dev/null "$BASE/chat")"
echo "$HDRS" | grep -qi '^content-security-policy: .*default-src .none.' || fail "/chat is missing the CSP header"
MHDRS="$(curl -fsS -D - -o /dev/null -H 'Authorization: Bearer p1:guest' "$BASE/v1/models")"
echo "$MHDRS" | grep -qi '^x-lls-tier: P1' || fail "x-lls-tier header"

echo "smoke OK on $BASE"

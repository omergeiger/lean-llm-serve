#!/bin/sh
# Pod start command: verify (or download once, then verify) the model on the network volume, then run llama-server.
# Refuses to start the server when the file hash does not match MODEL_SHA256 (S20). Inputs come only from the gateway's
# pod env, never from a request. The key stays in the environment (LLAMA_API_KEY), not on the command line.
set -eu

: "${ENGINE_KEY:?}" "${MODEL_SHA256:?}" "${MODEL_HF_REPO:?}" "${MODEL_FILE:?}"
case "$MODEL_SHA256" in *[!0-9a-f]* | "") echo "lls-engine: MODEL_SHA256 must be 64 lowercase hex" >&2; exit 64 ;; esac
[ "${#MODEL_SHA256}" -eq 64 ] || { echo "lls-engine: MODEL_SHA256 must be 64 lowercase hex" >&2; exit 64; }
case "$MODEL_FILE" in *[!A-Za-z0-9._-]* | .* | "") echo "lls-engine: bad MODEL_FILE" >&2; exit 64 ;; esac
case "$MODEL_HF_REPO" in */*/* | *[!A-Za-z0-9._/-]* | */ | /* | "") echo "lls-engine: bad MODEL_HF_REPO" >&2; exit 64 ;; esac

dir=/workspace/models
file="$dir/$MODEL_FILE"
marker="$dir/.verified"
want="$MODEL_SHA256  $MODEL_FILE"
mkdir -p "$dir"

if [ -f "$file" ] && [ -f "$marker" ] && [ "$(cat "$marker")" = "$want" ]; then
    echo "lls-engine: model already verified"
else
    rm -f "$marker"
    if [ ! -f "$file" ]; then
        echo "lls-engine: downloading $MODEL_FILE (first wake only)"
        curl -fL -C - --retry 5 --retry-delay 5 --proto '=https' --proto-redir '=https' --tlsv1.2 -o "$file.part" \
            "https://huggingface.co/$MODEL_HF_REPO/resolve/main/$MODEL_FILE"
        mv "$file.part" "$file"
    fi
    got=$(sha256sum "$file" | cut -d' ' -f1)
    if [ "$got" != "$MODEL_SHA256" ]; then
        echo "lls-engine: model hash mismatch; refusing to start (expected $MODEL_SHA256, got $got)" >&2
        exit 65
    fi
    printf '%s\n' "$want" > "$marker"
    echo "lls-engine: model verified"
fi

export LLAMA_API_KEY="$ENGINE_KEY"
unset ENGINE_KEY
# 4 slots x 8192 tokens of context; q8_0 KV cache needs flash attention. No --verbose, no prompt logging, no web UI,
# no slots endpoint. Only /health and /v1/models answer without the key.
exec /app/llama-server \
    --model "$file" \
    --host 0.0.0.0 --port 8080 \
    --parallel 4 --ctx-size 32768 \
    --cache-type-k q8_0 --cache-type-v q8_0 \
    --flash-attn on \
    --jinja -ngl 99 \
    --no-webui --no-slots

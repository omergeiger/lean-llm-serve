# Context-length tuning: slots versus context per request

Status: analysis only (O7 step 2, cycle 43, 2026-11-21). No default, code or deploy file is changed by this document. Every change below is for the human to make after the first deploy, from measured numbers.

Scope: the accepted serving stack (ADR-0001): RunPod Secure Cloud RTX A5000 24 GB, Qwen3-30B-A3B-Instruct-2507 GGUF Q4_K_M, llama.cpp `llama-server` (CUDA), q8_0 KV cache, flash attention on. Scheduling rules from ADR-0002 (P0 reserved slot, P1 per-key fairness) stay as they are; only their numbers change.

Labels used below:

- **[V]** verified against a cited source on 2026-11-21 (see section 8).
- **[C]** computed from [V] inputs with the formula in section 2.
- **[E]** estimate, not verified. Must be measured at first deploy (RUNBOOK step 7).

## 1. Current defaults

| Setting | Value | Where |
|---|---|---|
| `ENGINE_SLOTS` (= `--parallel`) | 4 | `src/lean_llm_serve/config.py`, `deploy/targets/runpod-engine/entrypoint.sh` |
| `--ctx-size` (total, all slots) | 32768 | `entrypoint.sh` (hard-coded, not read from env) |
| `MODEL_CONTEXT_TOKENS` (per slot) | 8192 | `config.py` |
| `P1_MAX_SLOTS` | 3 (one slot reserved for P0) | `config.py`, ADR-0002 |
| `P0_MAX_INPUT_TOKENS` / `P1_MAX_INPUT_TOKENS` | 6144 / 6144 | `config.py`, PRD A-13 |
| `P0_MAX_OUTPUT_TOKENS` / `P1_MAX_OUTPUT_TOKENS` | 2048 / 1024 | `config.py`, PRD A-13 and R-A-15 |
| Queue limits | P0 depth 20, wait 300 s; P1 depth 10, wait 120 s; request timeout 120 s | ADR-0002 |

Config rules the gateway enforces at startup (`config.py`): for each tier, input cap + output cap must not exceed `MODEL_CONTEXT_TOKENS`, and `P1_MAX_SLOTS` must be below `ENGINE_SLOTS`. Every configuration below satisfies both.

## 2. KV-cache memory per token

Model architecture from the published `config.json` [V, S1]: `Qwen3MoeForCausalLM`, 48 layers, 32 attention heads, **4 KV heads**, **head_dim 128**, no sliding window (`use_sliding_window: false`), 262,144 max positions.

llama.cpp allocates a K and a V tensor per layer of size (KV heads x head_dim) x `kv_size`, for the full context, at startup [V, S5]. So:

- Elements per token = 2 (K and V) x 48 layers x 4 KV heads x 128 = **49,152** [C].
- q8_0 stores 32 values in a 34-byte block (one fp16 scale + 32 int8) [V, S6], so 1.0625 bytes per element: **52,224 bytes (51 KiB) per token** [C].
- f16 (the llama.cpp default) would be 98,304 bytes per token [C]; q4_0 (18-byte blocks [V, S6]) 27,648 bytes [C].

| Total `--ctx-size` | KV q8_0 | KV f16 (for comparison) |
|---|---|---|
| 32,768 | 1.71 GB (1,632 MiB) [C] | 3.22 GB [C] |
| 49,152 | 2.57 GB (2,448 MiB) [C] | 4.83 GB [C] |
| 65,536 | 3.42 GB (3,264 MiB) [C] | 6.44 GB [C] |
| 98,304 | 5.13 GB (4,896 MiB) [C] | 9.66 GB [C] |

Cross-check: an independent measurement on Qwen3-Coder-30B-A3B (same 48 layers, 4 KV heads, head_dim 128 [V, S2]) at 128,000 tokens reports about 7 GB for q8_0 and 12.5 GB for f16 "context + KV cache" [V, S9]; the formula gives 6.69 GB and 12.58 GB [C]. The formula is consistent with that measurement.

## 3. How llama.cpp splits context across slots

- Without a unified KV cache, per-slot context is `n_ctx / n_parallel`, padded to a multiple of 256 [V, S4]. With `--kv-unified` every sequence may use the whole `n_ctx` from one shared pool [V, S4]. `--kv-unified` is on by default only when the slot count is auto [V, S3]; our entrypoint sets `--parallel` explicitly, so each slot gets a fixed `ctx-size / parallel` share. All configurations below keep that fixed split: it matches the gateway's fixed per-tier caps and gives predictable memory.
- A request whose prompt does not fit the slot is rejected with "exceeds the available context size" (error type `exceed_context_size`), not truncated [V, S4]. Context shift is off by default [V, S3]. The gateway's input and output caps keep requests below the slot size, so this path should not be reached.
- A quantized V cache requires flash attention; llama.cpp enables it automatically if FA is `auto`, and errors if FA is off [V, S5]. Our `--flash-attn on` satisfies this.
- `--fit` (default on) adjusts only unset arguments to fit device memory [V, S3]; we set `--ctx-size`, `--parallel` and `-ngl` explicitly, so it should not silently shrink them [E: confirm in the startup log].
- Prompt caching is on by default, and `--cache-ram` (default 8,192 MiB of host RAM) keeps evicted prompt caches for reuse [V, S3]. This softens the cost of fewer slots: a user's long conversation evicted from a slot can be restored from host RAM rather than fully re-processed [E: hit rate depends on traffic].
- The sources above are llama.cpp `master` at commit `3da11de1` (2026-11-21). The engine image pins `ghcr.io/ggml-org/llama.cpp@sha256:ae96e52f...`, whose digest was checked the same day; behavior should match, but confirm from the startup log lines `n_ctx_seq`, `kv_unified`, `KV buffer size` and `compute buffer size` [E].

## 4. VRAM budget

| Item | Value | Label |
|---|---|---|
| GPU memory | 24 GB GDDR6 (ECC) | [V, S7] |
| Weights, Q4_K_M file | 18.6 GB | [V, S8] |
| CUDA context, compute buffers, other | 0.8-1.5 GB | [E]; the S9 measurement implies about 0.4-1.1 GB beyond weights + KV on a different GPU and flags |
| Safety margin kept free | about 0.5 GB | [E]; compute buffers can grow past the size reserved at load |

Planning rule: treat "24 GB" as 24.0 x 10^9 bytes (conservative; the card is likely 24 GiB, which would add about 1.7 GB of room, but this is not verified). That leaves 24.0 - 18.6 - 1.5 - 0.5 = **about 3.4 GB for KV** in the worst case [E], so **65,536 total tokens of q8_0 KV (3.42 GB) is the planning ceiling**. 98,304 tokens (5.13 GB) does not fit the conservative budget and is not proposed.

Estimated totals: 32k total = 21.1-21.8 GB; 49k = 22.0-22.7 GB; 65k = 22.8-23.5 GB [E]. The design's earlier 21.5-22 GB for the current defaults is consistent.

## 5. Configurations

Turn-size assumption (all rows): each turn is a user message of about 100 tokens plus an assistant answer of A tokens, plus about 20 tokens of chat-template overhead per turn (two messages); no system prompt (add its size to the input if one is used). The whole conversation is resent each turn (PRD v5 M1.5 "Request pattern"), so turn N fits when (N - 1) x (A + 120) + 120 <= input cap. Two answer sizes as in PRD A-13: A = 400 (short) and A = 1,000 (long). All turn counts are [E] from that assumption; token counts in real chats vary widely, and Hebrew text tokenizes into more tokens than English.

| Config | Slots / `--ctx-size` | Context per slot (`MODEL_CONTEXT_TOKENS`) | Input cap P0 / P1 | Output cap P0 / P1 | KV q8_0 [C] | Est. VRAM [E] | Turns, A = 400 / 1,000 | `P1_MAX_SLOTS` |
|---|---|---|---|---|---|---|---|---|
| **A (current)** | 4 / 32,768 | 8,192 | 6,144 / 6,144 | 2,048 / 1,024 | 1.71 GB | 21.1-21.8 GB | about 12 / 6 | 3 |
| **B (4 x 16k)** | 4 / 65,536 | 16,384 | 12,288 / 12,288 | 4,096 / 2,048 | 3.42 GB | 22.8-23.5 GB | about 24 / 11 | 3 |
| **C (3 x 16k)** | 3 / 49,152 | 16,384 | 12,288 / 12,288 | 4,096 / 2,048 | 2.57 GB | 22.0-22.7 GB | about 24 / 11 | 2 |
| **D (2 x 32k)** | 2 / 65,536 | 32,768 | 28,672 / 28,672 | 4,096 / 2,048 | 3.42 GB | 22.8-23.5 GB | about 55 / 26 | 1 |

Notes on the caps: in every row P0 input + output equals the slot size and P1 leaves the rest unused (as today). Raising the P1 output cap to 2,048 in B, C and D also removes most FR-39 "cut off" notes on long P1 answers that A-13 accepts today. The output caps stay far below the model card's 16,384-token suggestion [V, S8]; the 120 s request timeout, not memory, is what bounds output length (see below).

### Effect on P0 reservation and queueing

- **A:** unchanged. P0 always has one free slot; up to 3 invited users run at once.
- **B:** same concurrency and same reservation as A, so no queueing change from slot count. Longer prompts make each request slower (more prefill, slower decode at long context [E]), so `avg_gen_s` and therefore the P1 retry-after grow somewhat. VRAM margin is the thinnest of the four (with D).
- **C:** P0 still has one reserved slot; P1 drops from 3 to 2 concurrent invited users. Retry-after (`ceil(... * avg_gen_s / slots)`) is about 4/3 of A's for the same backlog, and a P1 burst queues sooner against the 10-deep, 120 s limits. Two P0 clients plus two P1 users already fill it.
- **D:** P0 keeps one reserved slot but can only run two requests at once; P1 is limited to one invited user at a time. Retry-after doubles versus A. With 1 P1 slot, a 30 s average request [E] and the 120 s P1 wait, a fifth queued P1 request is likely to hit `queue_wait_timeout`. DebatingAgents-style multi-call flows and two parallel EnglishUnseenTutorAgent sessions would serialize behind any invited user. Only worth it if long single inputs (for example a long TextAuditAI document) matter more than concurrency.
- **All:** long prompts raise time to first token. Prefill speed for this model on an A5000 is not measured [E]; a cold 28k-token prompt in D could take tens of seconds, which counts against the 120 s request timeout and the P0 300 s wait. Prompt caching (section 3) makes later turns of the same chat cheap.

### Not proposed

- **f16 KV:** doubles KV memory (section 2) for no stated gain; only 32k total would fit.
- **q4_0 KV:** halves KV again (65k total = 1.81 GB [C]) and would allow about 6 x 16k, but quality is a risk: S9 reports that even q8_0 KV with Q4_K_M weights scored below f16 KV on its long-context benchmarks (preliminary results). Not without an eval.
- **`--kv-unified` shared pool:** lets one slot use the whole pool, but slots then compete for cells and the gateway's fixed caps no longer describe memory. Behavior when the pool is full is not documented in the sources read. Not for M1.

## 6. Recommendation

**Config B (4 slots x 16,384), gated on one measurement; fall back to C if the gate fails.** B doubles the per-request context and the P1 output cap with no change to slot count, P0 reservation or queueing, and stays within the conservative VRAM budget. C gives the same context with a larger margin at the cost of one P1 slot. D is not recommended for the current users (chat and multi-call flows), only for a later long-document need.

Gate, at first deploy with the current defaults (A), from `nvidia-smi` and the llama-server startup log:

1. Read memory used with the model loaded and one request served. If used is **at most about 20,200 MiB (21.2 GB)**, B adds about 1,632 MiB of KV plus a small compute-buffer increase and should stay below about 23 GB: choose B [E]. Otherwise choose C.
2. After switching, serve requests at full input size on all slots at once (P0 at 12,288 input + 4,096 output) and confirm no out-of-memory error and the log line `n_ctx_seq = 16384`.

Settings to change for B (C differs only in the slot counts):

- Gateway env: `ENGINE_SLOTS=4` (C: 3), `P1_MAX_SLOTS=3` (C: 2), `MODEL_CONTEXT_TOKENS=16384`, `P0_MAX_INPUT_TOKENS=12288`, `P1_MAX_INPUT_TOKENS=12288`, `P0_MAX_OUTPUT_TOKENS=4096`, `P1_MAX_OUTPUT_TOKENS=2048`.
- Engine: `--parallel 4 --ctx-size 65536` (C: `--parallel 3 --ctx-size 49152`).

**Gap against PRD A-13:** A-13 says later tuning is "by configuration only". The gateway side is env-only, but `--parallel` and `--ctx-size` are hard-coded in `deploy/targets/runpod-engine/entrypoint.sh`, so today a change needs an entrypoint edit and an engine image rebuild and republish (RUNBOOK step 5 and 7). A cheap extension point already exists: the gateway passes extra env to the pod (`RunPodHost` `extra_env`). The entrypoint could read the slot count and per-slot context from pod env, so the gateway and engine can never disagree. That is a small deploy-file change and needs the human's go-ahead (see the report); this document does not make it.

## 7. M2 impact

Longer per-slot context eases M2 (memory summaries, tool results and multi-turn agent loops all grow the prompt; TextAuditAI's agentic flow is the first target). Fewer slots hurts M2 multi-agent work, which issues parallel calls. B is the only option that helps the first without hurting the second. The model's 262,144-token native context [V, S1] is not the limit; VRAM is.

## 8. Sources (all checked 2026-11-21)

- S1: Qwen3-30B-A3B-Instruct-2507 `config.json`, https://huggingface.co/Qwen/Qwen3-30B-A3B-Instruct-2507/raw/main/config.json - layers, KV heads, head_dim, no sliding window, max positions.
- S2: Qwen3-Coder-30B-A3B-Instruct `config.json`, https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct/raw/main/config.json - same 48 / 4 / 128 shape (for the S9 cross-check).
- S3: llama.cpp server README (master), https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md - `-c`, `-np`, `-kvu` default, `-ctk/-ctv` values and f16 default, `-fa`, `--fit`, `--cache-prompt`, `--cache-ram`, `--context-shift` default off, `--kv-unified-per-slot`.
- S4: llama.cpp `src/llama-context.cpp` (per-slot `n_ctx_seq = n_ctx / n_seq_max`, padded to 256; full `n_ctx` when unified) and `tools/server/server-context.cpp` (`exceed_context_size` error, `n_ctx_slot`), master commit 3da11de1f1dde90c5e387b55683c7137a3ad4916, https://github.com/ggml-org/llama.cpp/blob/master/src/llama-context.cpp and https://github.com/ggml-org/llama.cpp/blob/master/tools/server/server-context.cpp
- S5: llama.cpp `src/llama-kv-cache.cpp` (K and V tensors sized n_embd_gqa x kv_size per layer at init) and `src/llama-context.cpp` (quantized V cache requires flash attention), same commit, https://github.com/ggml-org/llama.cpp/blob/master/src/llama-kv-cache.cpp
- S6: ggml `ggml/src/ggml-common.h` (`block_q8_0` = fp16 scale + 32 int8; `block_q4_0` = fp16 scale + 16 bytes), same commit, https://github.com/ggml-org/llama.cpp/blob/master/ggml/src/ggml-common.h
- S7: NVIDIA RTX A5000 product page, https://www.nvidia.com/en-us/products/workstations/rtx-a5000/ - "24GB GDDR6 with error-correction code (ECC)".
- S8: unsloth Qwen3-30B-A3B-Instruct-2507-GGUF model page, https://huggingface.co/unsloth/Qwen3-30B-A3B-Instruct-2507-GGUF - Q4_K_M 18.6 GB; 262,144 native context; suggested output length 16,384.
- S9: Jazdzyk, "Memory-Constrained Quantization Analysis of Qwen3-Coder-30B" (2026), https://pjazdzyk.github.io/articles/2026-02-qwen3-kv-cache-quantization/docs/Jazdzyk2026-Qwen3-Quantization-Analysis.html - measured KV + context memory at 128k on an RTX 5090 and preliminary KV-quantization quality results. A single independent write-up, used only as a cross-check.

Not found in any source (hence [E]): CUDA context and compute-buffer size for this model on an A5000 at these settings, usable VRAM in MiB, prefill and decode speed at long context, and pool-full behavior with `--kv-unified`.

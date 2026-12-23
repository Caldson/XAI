#!/usr/bin/env bash
# Launch llama.cpp server for xring-ai1.0:0.8b on a Hugging Face Docker Space.
set -euo pipefail

MODEL="${XAI_MODEL_PATH:-/models/xring-ai-0.8b-q8_0.gguf}"
MODEL_URL="${XAI_MODEL_URL:-https://huggingface.co/Caldson/xring-ai-0.8b/resolve/main/xring-ai-0.8b-q8_0.gguf}"
ALIAS="${XAI_MODEL_ALIAS:-xring-ai1.0:0.8b}"
PORT="${PORT:-8080}"
CTX="${XAI_CTX_SIZE:-4096}"
PARALLEL="${XAI_PARALLEL:-1}"
THREADS="${XAI_THREADS:-$(nproc 2>/dev/null || echo 2)}"

# The image normally contains the GGUF (see Dockerfile). If it is missing
# (e.g. a build arg skipped the download), fetch it once at startup.
if [ ! -s "${MODEL}" ]; then
  echo "[xring] model not found at ${MODEL}; downloading from ${MODEL_URL}" >&2
  mkdir -p "$(dirname "${MODEL}")"
  curl -fL --retry 5 --retry-delay 3 --connect-timeout 30 -o "${MODEL}" "${MODEL_URL}"
fi

ARGS=(
  --model "${MODEL}"
  --alias "${ALIAS}"
  --host 0.0.0.0
  --port "${PORT}"
  --ctx-size "${CTX}"
  --threads "${THREADS}"
  --threads-batch "${THREADS}"
  --parallel "${PARALLEL}"
  --jinja
  # Qwen3.5 template pre-fills an empty <think></think> when enable_thinking
  # is false; --reasoning off passes that flag explicitly and the budget of 0
  # is a belt-and-braces guard so any <think> the model still emits is closed
  # immediately. Mirrors the local Ollama Modelfile behaviour.
  --reasoning off
  --reasoning-budget 0
)

# Optional: protect the public endpoint. Set XAI_API_KEY as a Space secret,
# then configure the same value as Worker secret UPSTREAM_API_KEY.
if [ -n "${XAI_API_KEY:-}" ]; then
  ARGS+=(--api-key "${XAI_API_KEY}")
fi

echo "[xring] starting llama-server: alias=${ALIAS} ctx=${CTX} threads=${THREADS} parallel=${PARALLEL} port=${PORT}" >&2
exec /app/llama-server "${ARGS[@]}"

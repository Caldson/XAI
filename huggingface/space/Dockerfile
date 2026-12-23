# syntax=docker/dockerfile:1
# xring-ai1.0:0.8b on Hugging Face Docker Space (free CPU Basic).
# Base image: official llama.cpp CPU server image (Ubuntu 26.04, includes curl,
# entrypoint /app/llama-server, LLAMA_ARG_HOST=0.0.0.0, LLAMA_ARG_PORT=8080).
FROM ghcr.io/ggml-org/llama.cpp:server

ARG HF_ENDPOINT=https://huggingface.co
ARG MODEL_REPO=Caldson/xring-ai-0.8b
ARG MODEL_FILE=xring-ai-0.8b-q8_0.gguf
ARG MODEL_PATH=/models/xring-ai-0.8b-q8_0.gguf

USER root

# Bake the GGUF into the image so Space cold starts do not re-download it.
# The model repo is public, so no token is needed at build time.
RUN mkdir -p /models \
    && curl -fL --retry 5 --retry-delay 3 --connect-timeout 30 \
         -o "${MODEL_PATH}" \
         "${HF_ENDPOINT}/${MODEL_REPO}/resolve/main/${MODEL_FILE}" \
    && test -s "${MODEL_PATH}" \
    && ls -lh "${MODEL_PATH}"

COPY start.sh /app/start.sh
RUN chmod +x /app/start.sh

# Hugging Face Spaces routes external traffic to `app_port` (see README.md).
EXPOSE 8080

# The base image's ENTRYPOINT is /app/llama-server; replace it with our launcher.
ENTRYPOINT ["/app/start.sh"]

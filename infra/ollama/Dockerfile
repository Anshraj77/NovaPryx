FROM ollama/ollama:0.32.5

RUN apt-get update && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*
ENV OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS=/opt/ollama/models \
    OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_CONTEXT_LENGTH=1024 \
    OLLAMA_VULKAN=0 PYTHONUNBUFFERED=1
RUN useradd --system --create-home nova-model \
    && mkdir -p "$OLLAMA_MODELS" && chown -R nova-model /opt/ollama
USER nova-model
RUN set -eu; ollama serve >/tmp/ollama-build.log 2>&1 & pid=$!; \
    trap 'kill "$pid" 2>/dev/null || true' EXIT; \
    for attempt in $(seq 1 30); do ollama list >/dev/null 2>&1 && break; sleep 1; done; \
    ollama pull smollm2:135m-instruct-q4_0
COPY relay.py /opt/ollama/relay.py
ENTRYPOINT ["python3", "/opt/ollama/relay.py"]

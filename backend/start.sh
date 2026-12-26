#!/bin/bash
set -euo pipefail

api=(uvicorn novapryx.main:app --host 0.0.0.0 --port "${PORT:-8000}" --no-proxy-headers)

case "${1:-api}" in
    api) exec "${api[@]}" ;;
    demo) ;;
    *) echo 'Usage: novapryx-start [api|demo]' >&2; exit 2 ;;
esac

export NOVAPRYX_DISABLE_DELIVERY=1
export NOVAPRYX_REQUIRE_REDIS_TLS=1
celery=(celery -A novapryx.workflows.worker:celery_app)
pids=()
cleanup() {
    if ((${#pids[@]})); then
        kill "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

"${celery[@]}" worker --loglevel=INFO --pool=solo &
pids+=("$!")
"${celery[@]}" beat --loglevel=INFO --schedule=/tmp/novapryx-beat &
pids+=("$!")
"${api[@]}" &
pids+=("$!")
wait -n "${pids[@]}"
exit 1

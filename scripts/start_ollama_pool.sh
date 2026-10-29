#!/usr/bin/env bash
# Bring up the four GPU-pinned Ollama endpoints that scripts/run_pool.py expects.
#
# Why this exists: the system-wide ollama.service runs as User=ollama and reads
# /usr/share/ollama/.ollama/models, which is empty. The real 48G model store lives
# under ~/.ollama/models. Rather than reconfigure a shared system service,
# we run private per-GPU instances. They are not persistent, so this must be re-run
# at the start of any session that runs a sweep.
#
# Topology matches run_pool.py:
#   GPU0 -> :11450   fixed roles (user simulator + NL judge, gemma3:27b)
#   GPU1 -> :11441   agent under test
#   GPU2 -> :11442   agent under test
#   GPU3 -> :11443   agent under test
#
# Usage:  bash scripts/start_ollama_pool.sh
#         bash scripts/start_ollama_pool.sh --stop

set -euo pipefail

MODELS_DIR="${OLLAMA_MODELS:-$HOME/.ollama/models}"
LOG_DIR="${TMPDIR:-/tmp}/ollama-pool"
PORTS=(11450 11441 11442 11443)   # index == GPU id
# Ollama's default context is 4096 tokens, but the agent's fixed prompt (policy +
# tool schemas) is ~5k tokens and the 99th-percentile episode ~15k. Without this,
# every agent turn and judge call is silently truncated. 32768 is the native
# maximum of the qwen2.5 models. preflight_pool.py verifies it took effect.
CONTEXT_LENGTH="${OLLAMA_CONTEXT_LENGTH:-32768}"

if [[ "${1:-}" == "--stop" ]]; then
  for port in "${PORTS[@]}"; do
    pid_file="$LOG_DIR/$port.pid"
    if [[ -f "$pid_file" ]]; then
      pid=$(cat "$pid_file")
      kill "$pid" 2>/dev/null && echo "stopped :$port (pid $pid)" || echo ":$port not running"
      rm -f "$pid_file"
    fi
  done
  exit 0
fi

if [[ ! -d "$MODELS_DIR" ]]; then
  echo "error: model store not found at $MODELS_DIR" >&2
  exit 1
fi

mkdir -p "$LOG_DIR"

for gpu in "${!PORTS[@]}"; do
  port="${PORTS[$gpu]}"
  if curl -sf -m 2 "http://127.0.0.1:$port/api/tags" >/dev/null 2>&1; then
    echo "already up   :$port (GPU$gpu)"
    continue
  fi
  CUDA_VISIBLE_DEVICES="$gpu" \
  OLLAMA_HOST="127.0.0.1:$port" \
  OLLAMA_MODELS="$MODELS_DIR" \
  OLLAMA_MAX_LOADED_MODELS=1 \
  OLLAMA_CONTEXT_LENGTH="$CONTEXT_LENGTH" \
    setsid ollama serve >"$LOG_DIR/$port.log" 2>&1 &
  echo $! >"$LOG_DIR/$port.pid"
  echo "starting     :$port (GPU$gpu)"
done

echo "waiting for endpoints..."
for port in "${PORTS[@]}"; do
  for _ in $(seq 1 30); do
    if curl -sf -m 2 "http://127.0.0.1:$port/api/tags" >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
  if curl -sf -m 2 "http://127.0.0.1:$port/api/tags" >/dev/null 2>&1; then
    n=$(curl -s "http://127.0.0.1:$port/api/tags" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)["models"]))')
    echo "  READY :$port  ($n models visible)"
  else
    echo "  FAILED :$port  see $LOG_DIR/$port.log" >&2
    exit 1
  fi
done

echo
echo "Context length: $CONTEXT_LENGTH tokens"
echo "All four endpoints up. Preflight the roster before sweeping:"
echo "  python3 scripts/preflight_pool.py"

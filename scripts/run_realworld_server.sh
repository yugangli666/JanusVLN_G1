#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

export PYTHONPATH="$PWD/src:$PWD:${PYTHONPATH:-}"

MODEL_PATH="${JANUSVLN_MODEL_PATH:-/home/ubuntu/model/JanusVLN_Extra}"
HOST="${JANUSVLN_HOST:-0.0.0.0}"
PORT="${JANUSVLN_PORT:-5801}"
DEVICE="${JANUSVLN_DEVICE:-cuda:0}"
PYTHON_BIN="${PYTHON:-python}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN=python3
fi

"$PYTHON_BIN" realworld/http_realworld_server.py \
  --model-path "$MODEL_PATH" \
  --host "$HOST" \
  --port "$PORT" \
  --device "$DEVICE" \
  "$@"

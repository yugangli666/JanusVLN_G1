#!/usr/bin/env bash
set -euo pipefail

G1_REMOTE="${1:-${G1_LOG_REMOTE:-unitree@192.168.1.161}}"
G1_LOG_SOURCE="${G1_LOG_SOURCE:-/home/unitree/Intern_g1/g1_client/logs/}"
G1_LOG_DEST="${G1_LOG_DEST:-/home/ubuntu/InternNav/g1_logs_from_g1}"
G1_LOG_SSH_OPTS="${G1_LOG_SSH_OPTS:--o ConnectTimeout=8 -o StrictHostKeyChecking=accept-new}"

mkdir -p "$G1_LOG_DEST"
echo "[G1 LOG] Syncing ${G1_REMOTE}:${G1_LOG_SOURCE} -> ${G1_LOG_DEST}/"

if command -v rsync >/dev/null 2>&1; then
  rsync -avz -e "ssh ${G1_LOG_SSH_OPTS}" "${G1_REMOTE}:${G1_LOG_SOURCE}" "${G1_LOG_DEST}/"
else
  scp -r ${G1_LOG_SSH_OPTS} "${G1_REMOTE}:${G1_LOG_SOURCE%/}" "${G1_LOG_DEST}/"
fi

echo "[G1 LOG] Done: ${G1_LOG_DEST}/"

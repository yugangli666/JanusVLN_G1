#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"

set +u
# shellcheck disable=SC1091
source "$SCRIPT_DIR/ros_foxy_env.sh"
source_g1_ros_foxy
# shellcheck disable=SC1091
source "$SCRIPT_DIR/dds_interface.sh"
configure_cyclonedds_interface
set -u

cd "$SCRIPT_DIR"
exec "$PYTHON_BIN" "$SCRIPT_DIR/http_janusvln_client_g1.py" "$@"

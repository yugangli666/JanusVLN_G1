#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
set +u
# shellcheck disable=SC1091
source "$SCRIPT_DIR/ros_foxy_env.sh"
source_g1_ros_foxy
# shellcheck disable=SC1091
source "$SCRIPT_DIR/dds_interface.sh"
configure_cyclonedds_interface
set -u

CAMERA_NAME="${REALSENSE_CAMERA_NAME:-camera}"
COLOR_PROFILE="${REALSENSE_COLOR_PROFILE:-640,480,15}"
DEPTH_PROFILE="${REALSENSE_DEPTH_PROFILE:-640,480,15}"

exec ros2 launch realsense2_camera rs_launch.py \
  camera_name:="$CAMERA_NAME" \
  enable_color:=true \
  enable_depth:=true \
  align_depth.enable:=true \
  enable_sync:=true \
  rgb_camera.profile:="$COLOR_PROFILE" \
  depth_module.profile:="$DEPTH_PROFILE" \
  "$@"

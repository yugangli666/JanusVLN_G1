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

# Choose backend: "opencv" (default, works on Tegra ARM64) or "realsense"
D455_BACKEND="${D455_BACKEND:-opencv}"
VIDEO_DEVICE="${D455_VIDEO_DEVICE:-/dev/video4}"
IMAGE_WIDTH="${D455_IMAGE_WIDTH:-640}"
IMAGE_HEIGHT="${D455_IMAGE_HEIGHT:-480}"
FRAME_RATE="${D455_FRAME_RATE:-30}"

if [ "$D455_BACKEND" = "realsense" ]; then
  CAMERA_NAME="${REALSENSE_CAMERA_NAME:-camera}"
  COLOR_PROFILE="${REALSENSE_COLOR_PROFILE:-640,480,30}"
  DEPTH_PROFILE="${REALSENSE_DEPTH_PROFILE:-640,480,30}"
  exec ros2 launch realsense2_camera rs_launch.py \
    camera_name:="$CAMERA_NAME" \
    enable_color:=true \
    enable_depth:=true \
    enable_infra1:=false \
    enable_infra2:=false \
    enable_fisheye1:=false \
    enable_fisheye2:=false \
    enable_gyro:=false \
    enable_accel:=false \
    enable_pose:=false \
    enable_sync:=true \
    align_depth.enable:=true \
    rgb_camera.profile:="$COLOR_PROFILE" \
    depth_module.profile:="$DEPTH_PROFILE" \
    "$@"
else
  echo "Using OpenCV V4L2 backend: ${VIDEO_DEVICE} ${IMAGE_WIDTH}x${IMAGE_HEIGHT} @ ${FRAME_RATE} FPS"
  exec python3 "$SCRIPT_DIR/d455_rgb_publisher.py" \
    --ros-args \
    -p video_device:="$VIDEO_DEVICE" \
    -p width:="$IMAGE_WIDTH" \
    -p height:="$IMAGE_HEIGHT" \
    -p fps:="$FRAME_RATE"
fi

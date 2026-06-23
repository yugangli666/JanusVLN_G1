#!/bin/bash
set -e

cd "$(dirname "$0")"

export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp

if [ -f /opt/ros/humble/setup.bash ]; then
    source /opt/ros/humble/setup.bash
else
    echo "未找到 ROS 2 Humble: /opt/ros/humble/setup.bash" >&2
    exit 1
fi

UNITREE_SETUP=""
for candidate in \
    "$HOME/unitree_ros2/cyclonedds_ws/install/setup.bash" \
    "$HOME/unitree_ros2/install/setup.bash" \
    "$HOME/ros2_ws/install/setup.bash"; do
    if [ -f "$candidate" ]; then
        UNITREE_SETUP="$candidate"
        break
    fi
done

if [ -z "$UNITREE_SETUP" ]; then
    echo "未找到 Unitree ROS2 工作空间，请检查以下路径之一:" >&2
    echo "  $HOME/unitree_ros2/cyclonedds_ws/install/setup.bash" >&2
    echo "  $HOME/unitree_ros2/install/setup.bash" >&2
    echo "  $HOME/ros2_ws/install/setup.bash" >&2
    exit 1
fi
source "$UNITREE_SETUP"

if [ -z "${UNITREE_DDS_INTERFACE:-}" ]; then
    if ip link show enP8p1s0 >/dev/null 2>&1; then
        UNITREE_DDS_INTERFACE=enP8p1s0
    elif ip link show eth0 >/dev/null 2>&1; then
        UNITREE_DDS_INTERFACE=eth0
    elif ip link show wlan0 >/dev/null 2>&1; then
        UNITREE_DDS_INTERFACE=wlan0
    else
        UNITREE_DDS_INTERFACE=lo
    fi
fi
export UNITREE_DDS_INTERFACE
export CYCLONEDDS_URI="<CycloneDDS><Domain><General><Interfaces><NetworkInterface name=\"$UNITREE_DDS_INTERFACE\" priority=\"default\" multicast=\"default\" /></Interfaces></General></Domain></CycloneDDS>"

python3 realworld/g1_vln_client.py "$@"

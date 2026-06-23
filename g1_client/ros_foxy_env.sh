#!/usr/bin/env bash

# Source this file from the G1 launchers.  The robot image runs Ubuntu 20.04
# and ROS 2 Foxy; its generated ~/unitree_ros2/setup.sh also imports Noetic,
# so it must not be used by this client.

remove_ros_distribution_paths() {
  local variable value entry cleaned
  for variable in PATH LD_LIBRARY_PATH PYTHONPATH PKG_CONFIG_PATH; do
    value="${!variable:-}"
    cleaned=""
    local IFS=:
    for entry in $value; do
      [[ "$entry" == /opt/ros/* ]] && continue
      cleaned="${cleaned:+$cleaned:}$entry"
    done
    printf -v "$variable" '%s' "$cleaned"
    export "$variable"
  done

  unset AMENT_PREFIX_PATH CMAKE_PREFIX_PATH COLCON_PREFIX_PATH COLCON_CURRENT_PREFIX
  unset ROS_DISTRO ROS_VERSION ROS_PYTHON_VERSION ROS_PACKAGE_PATH ROS_ROOT ROS_ETC_DIR ROS_MASTER_URI
}

source_g1_ros_foxy() {
  local ros_setup="${ROS_SETUP:-/opt/ros/foxy/setup.bash}"
  local unitree_ros_setup="${UNITREE_ROS_SETUP:-$HOME/unitree_ros2/cyclonedds_ws/install/local_setup.bash}"
  local unitree_ros_domain_id="${UNITREE_ROS_DOMAIN_ID:-0}"
  local restore_nounset=0 source_status=0

  if [ ! -f "$ros_setup" ]; then
    echo "ROS 2 Foxy setup not found: $ros_setup" >&2
    return 1
  fi
  if [ ! -f "$unitree_ros_setup" ]; then
    echo "G1 Unitree Foxy workspace not found: $unitree_ros_setup" >&2
    echo "Set UNITREE_ROS_SETUP to a local_setup.bash that contains unitree_api and unitree_go." >&2
    return 1
  fi

  remove_ros_distribution_paths
  # ROS Foxy's generated setup reads optional variables without defaults.
  # It therefore cannot be sourced directly from a shell using `set -u`.
  if [[ $- == *u* ]]; then
    restore_nounset=1
    set +u
  fi
  # shellcheck disable=SC1090
  source "$ros_setup" || source_status=$?
  # shellcheck disable=SC1090
  if [ "$source_status" -eq 0 ]; then
    source "$unitree_ros_setup" || source_status=$?
  fi
  if [ "$restore_nounset" -eq 1 ]; then
    set -u
  fi
  if [ "$source_status" -ne 0 ]; then
    return "$source_status"
  fi
  export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
  export ROS_DOMAIN_ID="$unitree_ros_domain_id"

  if [ "${ROS_DISTRO:-}" != "foxy" ]; then
    echo "Foxy was not active after setup (ROS_DISTRO=${ROS_DISTRO:-unset})." >&2
    return 1
  fi
  if ! ros2 pkg prefix unitree_api >/dev/null 2>&1 || ! ros2 pkg prefix unitree_go >/dev/null 2>&1; then
    echo "The selected Unitree workspace must provide unitree_api and unitree_go." >&2
    return 1
  fi
}

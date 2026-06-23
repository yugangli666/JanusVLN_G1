#!/usr/bin/env python3
"""Minimal V4L2 RGB publisher for Intel RealSense D455 on NVIDIA Tegra ARM64.
Reads /dev/video4 (D455 RGB stream) via OpenCV and publishes to /camera/color/image_raw.
"""
import os
import re
import sys

import cv2
import rclpy
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image


def open_v4l2_capture(device):
    """Open a V4L2 device by index, which is required by this Tegra OpenCV build."""
    device_path = os.path.realpath(str(device))
    match = re.fullmatch(r"/dev/video(\d+)", device_path)
    if match is None:
        raise ValueError(f"Expected a V4L2 /dev/videoN node, got: {device!r}")
    return cv2.VideoCapture(int(match.group(1)), cv2.CAP_V4L2)


def to_rgb8(frame):
    """Convert the D455's YUYV frame (or OpenCV BGR frame) to RGB."""
    if frame.ndim == 2:
        if frame.shape[1] % 2:
            raise ValueError(f"Unexpected single-channel frame shape: {frame.shape}")
        frame = frame.reshape(frame.shape[0], frame.shape[1] // 2, 2)
    if frame.ndim == 3 and frame.shape[2] == 2:
        return cv2.cvtColor(frame, cv2.COLOR_YUV2RGB_YUYV)
    if frame.ndim == 3 and frame.shape[2] == 3:
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    raise ValueError(f"Unexpected captured frame shape: {frame.shape}")


class D455RgbPublisher(Node):
    def __init__(self, device="/dev/video4", width=640, height=480, fps=30):
        super().__init__("d455_rgb_publisher")
        self.declare_parameter("video_device", device)
        self.declare_parameter("width", width)
        self.declare_parameter("height", height)
        self.declare_parameter("fps", fps)

        device = self.get_parameter("video_device").value
        width = self.get_parameter("width").value
        height = self.get_parameter("height").value
        fps = self.get_parameter("fps").value

        self.get_logger().info(f"Opening D455 RGB: {device} {width}x{height} @ {fps}fps")

        try:
            self.cap = open_v4l2_capture(device)
        except ValueError as exc:
            self.get_logger().error(str(exc))
            sys.exit(1)
        if not self.cap.isOpened():
            self.get_logger().error(f"Failed to open {device}")
            sys.exit(1)

        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"YUYV"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.cap.set(cv2.CAP_PROP_FPS, fps)

        actual_w = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_h = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        actual_fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.get_logger().info(f"Actual: {actual_w}x{actual_h} @ {actual_fps:.1f}fps")

        qos = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            history=HistoryPolicy.KEEP_LAST,
            depth=5,
        )
        self.pub = self.create_publisher(Image, "/camera/color/image_raw", qos)
        self.bridge = CvBridge()
        self.timer = self.create_timer(1.0 / fps, self.publish_frame)
        self.frame_count = 0

    def publish_frame(self):
        ret, frame = self.cap.read()
        if not ret:
            self.get_logger().warn("Failed to read frame", throttle_duration_sec=5.0)
            return
        try:
            rgb_frame = to_rgb8(frame)
        except ValueError as exc:
            self.get_logger().error(str(exc), throttle_duration_sec=5.0)
            return
        msg = self.bridge.cv2_to_imgmsg(rgb_frame, encoding="rgb8")
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "camera_color_frame"
        self.pub.publish(msg)
        self.frame_count += 1
        if self.frame_count % 90 == 0:
            self.get_logger().info(f"Published {self.frame_count} frames")

    def close(self):
        self.cap.release()
        self.get_logger().info(f"D455 RGB publisher stopped ({self.frame_count} frames)")


def main():
    rclpy.init()
    node = D455RgbPublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.close()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()

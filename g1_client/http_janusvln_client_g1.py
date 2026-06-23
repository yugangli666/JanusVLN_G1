#!/usr/bin/env python3
"""ROS 2 Foxy client that executes JanusVLN discrete actions on Unitree G1."""

import argparse
import json
import math
import threading
import time
import uuid

import numpy as np
import rclpy
import requests
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image
from unitree_api.msg import Request, RequestHeader, RequestIdentity
from unitree_go.msg import SportModeState

from run_logger import RunLogger


ACTIONS = {"MOVE_FORWARD", "TURN_LEFT", "TURN_RIGHT", "STOP"}


def clamp(value, low, high):
    return max(low, min(high, value))


def wrap_angle(angle):
    return (angle + math.pi) % (2.0 * math.pi) - math.pi


class G1JanusClient(Node):
    def __init__(self, runtime_args):
        super().__init__("janusvln_g1_client")
        self.args = runtime_args
        self.lock = threading.Lock()
        self.frame_event = threading.Event()
        self.shutdown_event = threading.Event()
        self.stop_reason = None
        self.navigation_stopped = False
        self.first_request = True
        self.frame_id = 0
        self.last_planned_frame_id = -1
        self.latest_rgb = None
        self.odom = None
        self.goal = None
        self.action_count = 0

        qos = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            history=HistoryPolicy.KEEP_LAST,
            depth=10,
        )
        self.control_pub = self.create_publisher(Request, self.args.control_topic, 5)
        self.create_subscription(Image, self.args.rgb_topic, self.rgb_callback, qos)
        self.create_subscription(SportModeState, self.args.odom_topic, self.odom_callback, qos)
        self.control_timer = self.create_timer(self.args.control_period, self.control_tick)
        self.bridge = CvBridge()
        self.logger = RunLogger(self.args.log_dir, self.args.instruction, self.args.server_url)
        self.planner_thread = threading.Thread(target=self.planner_loop, daemon=True)

        self.get_logger().info(
            "JanusVLN G1 client ready: "
            f"RGB={self.args.rgb_topic}, odom={self.args.odom_topic}, control={self.args.control_topic}"
        )

    def start(self):
        self.planner_thread.start()

    def rgb_callback(self, message):
        try:
            image = self.bridge.imgmsg_to_cv2(message, desired_encoding=self.args.rgb_encoding)
            if self.args.rgb_encoding == "bgr8":
                image = image[:, :, ::-1]
            image = np.ascontiguousarray(image[:, :, :3])
        except Exception as exc:
            self.get_logger().error(f"RGB conversion failed: {exc}")
            return
        with self.lock:
            self.latest_rgb = image
            self.frame_id += 1
        self.frame_event.set()

    def odom_callback(self, message):
        try:
            odom = np.array(
                [
                    float(message.position[0]),
                    float(message.position[1]),
                    float(message.imu_state.rpy[2]),
                    float(message.velocity[0]),
                    float(message.yaw_speed),
                ],
                dtype=np.float64,
            )
        except (IndexError, TypeError, ValueError) as exc:
            self.get_logger().error(f"Invalid G1 odometry: {exc}")
            return
        with self.lock:
            self.odom = odom

    def snapshot(self):
        with self.lock:
            rgb = None if self.latest_rgb is None else self.latest_rgb.copy()
            odom = None if self.odom is None else self.odom.copy()
            return rgb, odom, self.frame_id

    def planner_loop(self):
        while rclpy.ok() and not self.shutdown_event.is_set():
            self.frame_event.wait(timeout=0.25)
            if self.navigation_stopped:
                return
            rgb, odom, frame_id = self.snapshot()
            if rgb is None or odom is None or frame_id == self.last_planned_frame_id:
                continue
            self.frame_event.clear()
            self.last_planned_frame_id = frame_id

            request_data = {
                "reset": self.first_request,
                "instruction": self.args.instruction,
                "session_id": self.args.session_id,
                "idx": self.action_count,
            }
            started = time.monotonic()
            try:
                response = requests.post(
                    self.args.server_url,
                    files={"image": ("rgb.jpg", self.encode_jpeg(rgb), "image/jpeg")},
                    data={"json": json.dumps(request_data, ensure_ascii=False)},
                    timeout=self.args.http_timeout,
                )
                response.raise_for_status()
                response_data = response.json()
            except Exception as exc:
                self.get_logger().error(f"HTTP inference failed; stopping: {exc}")
                self.stop_navigation("http_error")
                self.logger.log_step(
                    rgb,
                    {"error": str(exc)},
                    {"action": "STOP", "reason": "http_error"},
                    (time.monotonic() - started) * 1000.0,
                )
                return

            self.first_request = False
            action = str(response_data.get("action", "STOP")).upper()
            valid = bool(response_data.get("valid", False))
            if action not in ACTIONS or not valid:
                action = "STOP"
                response_data["client_safety_override"] = "invalid_or_ambiguous_server_action"
            command = self.apply_action(action, odom)
            self.logger.log_step(rgb, response_data, command, (time.monotonic() - started) * 1000.0)

            if action == "STOP":
                return
            self.action_count += 1
            if self.action_count >= self.args.max_steps:
                self.stop_navigation("max_steps")
                return
            elapsed = time.monotonic() - started
            if elapsed < self.args.plan_period:
                time.sleep(self.args.plan_period - elapsed)

    def encode_jpeg(self, image):
        from PIL import Image as PILImage
        import io

        buffer = io.BytesIO()
        PILImage.fromarray(image).save(buffer, format="JPEG", quality=self.args.jpeg_quality)
        return buffer.getvalue()

    def apply_action(self, action, odom):
        if action == "STOP":
            self.stop_navigation("model_stop")
            return {"action": action, "goal": None, "status": "stopped"}

        x, y, yaw = odom[:3]
        if action == "MOVE_FORWARD":
            goal = np.array(
                [
                    x + self.args.forward_step * math.cos(yaw),
                    y + self.args.forward_step * math.sin(yaw),
                    yaw,
                ]
            )
        elif action == "TURN_LEFT":
            goal = np.array([x, y, wrap_angle(yaw + math.radians(self.args.turn_degrees))])
        else:  # TURN_RIGHT
            goal = np.array([x, y, wrap_angle(yaw - math.radians(self.args.turn_degrees))])
        with self.lock:
            self.goal = goal
        self.get_logger().info(f"Executing {action}: goal={goal.tolist()}")
        return {"action": action, "goal": goal.round(5).tolist(), "status": "active"}

    def control_tick(self):
        if self.navigation_stopped:
            return
        with self.lock:
            odom = None if self.odom is None else self.odom.copy()
            goal = None if self.goal is None else self.goal.copy()
        if odom is None or goal is None:
            return

        dx, dy = goal[0] - odom[0], goal[1] - odom[1]
        forward_error = dx * math.cos(odom[2]) + dy * math.sin(odom[2])
        yaw_error = wrap_angle(goal[2] - odom[2])
        if abs(forward_error) <= self.args.position_tolerance and abs(yaw_error) <= self.args.yaw_tolerance:
            with self.lock:
                self.goal = None
            self.publish_velocity(0.0, 0.0)
            return

        velocity = clamp(self.args.linear_gain * forward_error, 0.0, self.args.max_v)
        yaw_rate = clamp(self.args.angular_gain * yaw_error, -self.args.max_w, self.args.max_w)
        if abs(forward_error) <= self.args.position_tolerance:
            velocity = 0.0
        if abs(yaw_error) <= self.args.yaw_tolerance:
            yaw_rate = 0.0
        self.publish_velocity(velocity, yaw_rate)

    def publish_velocity(self, vx, vyaw):
        vx = clamp(float(vx), -self.args.max_v, self.args.max_v)
        vyaw = clamp(float(vyaw), -self.args.max_w, self.args.max_w)
        command = {"velocity": [vx, 0.0, vyaw], "duration": self.args.command_duration}
        if self.args.dry_run:
            self.get_logger().debug(f"dry-run velocity: {command}")
            return
        request_id = RequestIdentity()
        request_id.api_id = self.args.move_api_id
        header = RequestHeader()
        header.identity = request_id
        message = Request()
        message.header = header
        message.parameter = json.dumps(command)
        self.control_pub.publish(message)

    def send_fsm_command(self, fsm_id):
        if self.args.dry_run:
            self.get_logger().info(f"dry-run FSM command: {fsm_id}")
            return
        request_id = RequestIdentity()
        request_id.api_id = self.args.fsm_api_id
        header = RequestHeader()
        header.identity = request_id
        message = Request()
        message.header = header
        message.parameter = json.dumps({"data": fsm_id})
        self.control_pub.publish(message)

    def initialize_robot(self):
        for name, fsm_id, delay in (("Damp", 1, 3.0), ("StandUp", 4, 10.0), ("Start locomotion", 500, 3.0)):
            self.get_logger().info(f"G1 FSM: {name} ({fsm_id})")
            self.send_fsm_command(fsm_id)
            time.sleep(delay)

    def stop_navigation(self, reason):
        if self.navigation_stopped:
            return
        self.navigation_stopped = True
        self.stop_reason = reason
        with self.lock:
            self.goal = None
        for _ in range(3):
            self.publish_velocity(0.0, 0.0)
            time.sleep(0.05)
        self.get_logger().warn(f"Navigation stopped: {reason}")

    def close(self, reason=None):
        self.shutdown_event.set()
        self.stop_navigation(reason or self.stop_reason or "shutdown")
        self.logger.finalize(self.stop_reason or reason or "shutdown")


def parse_args():
    parser = argparse.ArgumentParser(description="Run JanusVLN discrete navigation on a Unitree G1 (ROS 2 Foxy).")
    parser.add_argument("--server-url", required=True, help="e.g. http://WORKSTATION_IP:5801/eval_janus")
    parser.add_argument("--instruction", required=True)
    parser.add_argument("--session-id", default=f"g1-{uuid.uuid4().hex}")
    parser.add_argument("--rgb-topic", default="/camera/color/image_raw")
    parser.add_argument("--odom-topic", default="/lf/odommodestate")
    parser.add_argument("--control-topic", default="/api/sport/request")
    parser.add_argument("--rgb-encoding", choices=("rgb8", "bgr8"), default="rgb8")
    parser.add_argument("--http-timeout", type=float, default=90.0)
    parser.add_argument("--plan-period", type=float, default=0.3)
    parser.add_argument("--control-period", type=float, default=0.1)
    parser.add_argument("--max-steps", type=int, default=80)
    parser.add_argument("--forward-step", type=float, default=0.25)
    parser.add_argument("--turn-degrees", type=float, default=15.0)
    parser.add_argument("--max-v", type=float, default=0.25)
    parser.add_argument("--max-w", type=float, default=0.35)
    parser.add_argument("--linear-gain", type=float, default=1.2)
    parser.add_argument("--angular-gain", type=float, default=1.5)
    parser.add_argument("--position-tolerance", type=float, default=0.03)
    parser.add_argument("--yaw-tolerance", type=float, default=0.06)
    parser.add_argument("--command-duration", type=float, default=0.5)
    parser.add_argument("--move-api-id", type=int, default=7105)
    parser.add_argument("--fsm-api-id", type=int, default=7101)
    parser.add_argument("--jpeg-quality", type=int, default=90)
    parser.add_argument("--log-dir", default="./logs")
    parser.add_argument("--init-robot", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Do not publish Unitree FSM or velocity commands.")
    return parser.parse_args()


def main():
    args = parse_args()
    if args.max_steps < 1 or args.forward_step <= 0 or args.plan_period < 0 or args.control_period <= 0:
        raise ValueError("invalid navigation limits")
    rclpy.init()
    client = None
    try:
        client = G1JanusClient(args)
        if args.init_robot:
            client.initialize_robot()
        else:
            client.get_logger().warn("--init-robot not set; G1 must already be standing and in locomotion mode.")
        client.start()
        rclpy.spin(client)
    except KeyboardInterrupt:
        print("\n[MAIN] Ctrl+C received; stopping G1.")
    finally:
        if client is not None:
            client.close("keyboard_interrupt" if not client.stop_reason else client.stop_reason)
            client.destroy_node()
        try:
            rclpy.shutdown()
        except Exception:
            pass


if __name__ == "__main__":
    main()

# G1 Client Runtime

This folder is copied to the Unitree G1 robot PC.

It captures RealSense RGB/depth, sends observations to a workstation VLN HTTP server, parses the returned action or trajectory, controls the G1, and logs the full run.

## Files

```text
http_internvla_client_g1.py
  Main ROS2 G1 navigation client.

controllers.py
  PID and MPC controller helpers.

thread_utils.py
  Reader/writer lock helper.

utils/navigation_logger.py
  RGB/depth/action logging and manual annotation.

run_g1_client.sh
  Convenience launcher.

run_d455_camera.sh
  RealSense D455 launcher.

dds_interface.sh
  CycloneDDS network interface helper.

requirements_g1.txt
  Extra Python dependencies.
```

## Install

```bash
cd /home/unitree/Intern_g1/g1_client
python3 -m pip install -r requirements_g1.txt
```

Source ROS/Unitree workspaces:

```bash
source ~/unitree_ros2/setup.sh
source ~/ros2_ws/install/setup.bash
```

## Run Camera

```bash
bash run_d455_camera.sh
```

## Run Client

```bash
bash run_g1_client.sh \
  --server_url http://<WORKSTATION_IP>:5801/eval_dual \
  --model-name YourVLNModelName \
  --instruction "Your navigation instruction." \
  --log-dir ./logs
```

Default ROS topics:

```text
RGB:     /camera/camera/color/image_raw
Depth:   /camera/camera/aligned_depth_to_color/image_raw
Odom:    /lf/odommodestate
Control: /api/sport/request
```

If your topics differ:

```bash
bash run_g1_client.sh \
  --server_url http://<WORKSTATION_IP>:5801/eval_dual \
  --rgb_topic /camera/camera/color/image_raw \
  --depth_topic /camera/camera/aligned_depth_to_color/image_raw \
  --odom_topic /lf/odommodestate \
  --control_topic /api/sport/request \
  --model-name YourVLNModelName \
  --instruction "..."
```

## Safety

The client treats:

```json
{"discrete_action": [0]}
```

as STOP and sends zero velocity to the G1.

It also stops safely after repeated right-turn outputs:

```bash
--right-turn-stop-count 6
```

Disable this protection:

```bash
--right-turn-stop-count 0
```

Only use `--init_robot` when the robot is safely supported and you want this client to send the G1 FSM sequence.

## Logs

Each run creates:

```text
logs/run_YYYYMMDD_HHMMSS/
  rgb/
  depth/
  actions.jsonl
  meta.json
  result.txt
```

After the client exits, it asks for manual success/failure annotation.

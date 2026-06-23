# G1 VLN Model Runtime Package

This package is for running a custom VLN model on a Unitree G1.

It is split into two parts:

```text
g1_client_runtime/
  Files copied to the G1 robot PC. This captures RGB/depth, sends HTTP requests to your VLN server, parses model outputs, drives G1, and logs each run.

server_protocol/
  Protocol documentation and a minimal Flask server template for your workstation-side VLN model.

tools/
  Helper scripts for pulling G1 logs back to the workstation.
```

The package does not include any model weights.

## 1. Copy To G1

On the workstation:

```bash
scp -r g1_client_runtime unitree@<G1_IP>:/home/unitree/Intern_g1/g1_client
```

On the G1:

```bash
cd /home/unitree/Intern_g1/g1_client
python3 -m pip install -r requirements_g1.txt
```

Source ROS2 and Unitree workspaces:

```bash
source ~/unitree_ros2/setup.sh
source ~/ros2_ws/install/setup.bash
```

Start the RealSense D455:

```bash
bash run_d455_camera.sh
```

## 2. Start Your VLN Server

On the workstation, your new project should expose:

```text
POST http://<WORKSTATION_IP>:5801/eval_dual
```

See:

```text
server_protocol/HTTP_SERVER_PROTOCOL.md
server_protocol/minimal_eval_dual_server.py
```

## 3. Run G1 Client

On the G1:

```bash
cd /home/unitree/Intern_g1/g1_client

bash run_g1_client.sh \
  --server_url http://<WORKSTATION_IP>:5801/eval_dual \
  --model-name YourVLNModelName \
  --instruction "Your navigation instruction." \
  --log-dir ./logs
```

Useful safety options:

```bash
--right-turn-stop-count 6
```

`discrete_action == [0]` is treated as STOP. The client clears the active PID/MPC target and sends zero velocity.

Set this to disable repeated-right-turn safety stop:

```bash
--right-turn-stop-count 0
```

## 4. Logs

Each G1 run creates:

```text
logs/run_YYYYMMDD_HHMMSS/
  rgb/
  depth/
  actions.jsonl
  meta.json
  result.txt
```

After the client exits, it asks for manual success/failure annotation.

Pull logs back to the workstation:

```bash
bash tools/sync_g1_logs_from_workstation.sh unitree@<G1_IP>
```

Default destination:

```text
/home/ubuntu/InternNav/g1_logs_from_g1/
```

# JanusVLN + Unitree G1 实机部署

本文档记录 JanusVLN 在 Unitree G1 上的部署入口。当前主项目已按 `deploy_packages/g1_vln_model_runtime` 中的 InternNav 稳定版运行时对齐：

- 模型服务器加载 `/home/ubuntu/model/JanusVLN_Extra`，提供 `POST /eval_dual`，并保留旧的 `POST /eval_vln` 兼容入口。
- G1 客户端订阅 RealSense RGB/depth 和 G1 odom，向服务器发送 multipart HTTP 请求。
- 客户端优先支持服务端返回 `trajectory` 并用 MPC 跟踪；也兼容 `discrete_action`，用 PID 小步闭环执行。
- JanusVLN 当前实机封装输出离散动作：`0 STOP`、`1 MOVE_FORWARD`、`2 TURN_LEFT`、`3 TURN_RIGHT`。
- 每次运行会保存 RGB、depth、动作、服务端响应和人工标注结果。

## 1. 模型服务器启动

在模型服务器上：

```bash
cd ~/JanusVLN
conda activate janusvln
pip install -e .
bash scripts/run_realworld_server.sh
```

默认参数：

```text
model path: /home/ubuntu/model/JanusVLN_Extra
host: 0.0.0.0
port: 5801
device: cuda:0
endpoint: /eval_dual
```

可用环境变量覆盖：

```bash
export JANUSVLN_MODEL_PATH=/home/ubuntu/model/JanusVLN_Extra
export JANUSVLN_DEVICE=cuda:0
export JANUSVLN_PORT=5801
bash scripts/run_realworld_server.sh --save-images
```

健康检查：

```bash
curl http://127.0.0.1:5801/health
```

G1 端访问模型服务器时，把 `127.0.0.1` 换成模型服务器在机器人网络中的 IP。

## 2. G1 端依赖和 topic 检查

G1 上需要 ROS2 Humble、Unitree ROS2 message 包、RealSense topic、`rclpy`、`cv_bridge`，以及轻量 Python 依赖：

```bash
cd ~/JanusVLN
python3 -m pip install -r realworld/requirements_g1.txt
```

先检查 topic：

```bash
source /opt/ros/humble/setup.bash
source ~/unitree_ros2/cyclonedds_ws/install/setup.bash
ros2 topic info /camera/camera/color/image_raw
ros2 topic info /camera/camera/aligned_depth_to_color/image_raw
ros2 topic info /lf/odommodestate
ros2 topic info /api/sport/request
```

如果你的 RealSense topic 没有 `/camera/camera` 前缀，启动客户端时用参数覆盖。

## 3. G1 客户端启动

启动客户端：

```bash
cd ~/JanusVLN
./run_g1_vln_client.sh \
  --server-url http://192.168.0.170:5801/eval_dual \
  --model-name JanusVLN_Extra \
  --instruction "Walk straight ahead, pass the cabinet, and stop near the glass door." \
  --log-dir ./logs
```

常用 topic 覆盖：

```bash
./run_g1_vln_client.sh \
  --server-url http://SERVER_IP:5801/eval_dual \
  --rgb-topic /camera/color/image_raw \
  --depth-topic /camera/aligned_depth_to_color/image_raw \
  --odom-topic /lf/odommodestate \
  --control-topic /api/sport/request \
  --debug-cmd-vel-topic /cmd_vel \
  --instruction "..."
```

`run_g1_vln_client.sh` 会自动 source ROS2 和以下路径中第一个存在的 Unitree workspace：

```text
~/unitree_ros2/cyclonedds_ws/install/setup.bash
~/unitree_ros2/install/setup.bash
~/ros2_ws/install/setup.bash
```

如果需要让客户端执行 G1 初始化流程：

```bash
./run_g1_vln_client.sh --init-robot --instruction "..."
```

只在确认机器人周围安全、急停可用、且需要从当前状态进入 locomotion 时使用 `--init-robot`。

## 4. HTTP 协议

G1 客户端发送：

```text
POST http://SERVER_IP:5801/eval_dual
multipart form-data:
  image: JPEG RGB image
  depth: PNG uint16 depth image, depth_meters * 10000
  json: {"reset": true, "idx": -1, "instruction": "..."}
```

服务端可返回离散动作：

```json
{"discrete_action": [1]}
```

也可返回局部轨迹：

```json
{
  "trajectory": [[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.2, 0.0, 0.0], [0.3, 0.0, 0.0], [0.4, 0.0, 0.0]],
  "pixel_goal": [320, 240]
}
```

JanusVLN 当前服务端会返回 `action` 和 `discrete_action` 两个字段，便于兼容旧客户端和 InternNav 稳定版客户端。

## 5. 日志和安全选项

每次 G1 运行会创建：

```text
logs/run_YYYYMMDD_HHMMSS/
  rgb/
  depth/
  actions.jsonl
  meta.json
  result.txt
```

客户端退出时会询问本次导航是否成功，并写入 `result.txt`。

常用安全参数：

```bash
./run_g1_vln_client.sh \
  --server-url http://SERVER_IP:5801/eval_dual \
  --instruction "..." \
  --right-turn-stop-count 6 \
  --max-v 0.4 \
  --max-w 0.4
```

`--right-turn-stop-count 6` 表示连续 6 次收到 `[3,3,3,3]` 右转动作后安全停止。设置为 `0` 可关闭。

## 6. 调试要点

- `curl http://SERVER_IP:5801/health` 应返回 JSON。
- `curl http://SERVER_IP:5801/eval_dual` 返回 405 是正常的，因为推理接口要求 POST 图像。
- G1 客户端持续等待 RGB/depth 时，检查 RealSense topic 名称和 `cv_bridge`。
- 持续等待 odom 时，检查 `/lf/odommodestate`，必要时改用现场实际 topic。
- 如果 `/api/sport/request` 有消息但机器人不动，确认 G1 已进入 locomotion 状态，必要时再用 `--init-robot`。
- 如果 MPC trajectory 模式不可用，服务端返回 `discrete_action` 即可让客户端走 PID 离散动作模式。

## 7. 文件入口

- 模型服务：`realworld/http_realworld_server.py`
- Janus 实机推理封装：`src/janusvln_realworld.py`
- G1 客户端：`realworld/g1_vln_client.py`
- 控制器：`realworld/controllers.py`
- 日志：`realworld/navigation_logger.py`
- G1 依赖：`realworld/requirements_g1.txt`
- G1 启动脚本：`run_g1_vln_client.sh`
- 服务端启动脚本：`scripts/run_realworld_server.sh`

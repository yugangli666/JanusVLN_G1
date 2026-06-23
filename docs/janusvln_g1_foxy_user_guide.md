# JanusVLN Unitree G1 使用说明（Ubuntu 20.04 + ROS 2 Foxy）

本说明对应当前已验证的 Unitree G1 部署：G1 使用 ROS 2 Foxy 与 D455 RGB 相机，工作站运行 JanusVLN 模型服务。客户端将 RGB 图像发送到工作站的 `/eval_janus`，再将模型返回的离散动作转换为 G1 的运动目标。

> 安全提示：真实运行会向 `/api/sport/request` 发布 Unitree 运动请求。首次联调和每次改动后必须先使用 `--dry-run`。机器人周围应保持空旷，急停和示教器须可立即操作。不要在无人看护时运行客户端。

## 1. 当前部署信息

| 项目 | 当前值 |
| --- | --- |
| 工作站 | `192.168.0.170` |
| G1 主机 | `unitree@192.168.0.225` |
| 工作站项目 | `/home/ubuntu/JanusVLN` |
| G1 项目 | `~/JanusVLN_G1` |
| 模型权重 | `/home/ubuntu/model/JanusVLN_Extra` |
| 模型接口 | `http://192.168.0.170:5801/eval_janus` |
| 健康检查 | `http://192.168.0.170:5801/healthz` |
| G1 ROS | ROS 2 Foxy |
| 相机 | Intel RealSense D455，RGB 话题 `/camera/color/image_raw` |
| G1 里程计 | `/lf/odommodestate` |
| G1 控制话题 | `/api/sport/request` |

### 不要混用两套协议

本仓库还包含一套本地 Humble/RGB-D 运行时。它和当前 G1 Foxy 部署不兼容。

| 部署 | 客户端 | 服务端接口 | 不应混用 |
| --- | --- | --- | --- |
| 本说明的 Foxy 部署 | `g1_client/run_g1_client.sh` | `/eval_janus` | 不要连接 `/eval_dual` |
| 本地 Humble/RGB-D 部署 | `run_g1_vln_client.sh` | `/eval_dual` | 不要连接 `/eval_janus` |

两个服务默认都会占用 5801 端口。同一工作站同一时间只能启动其中一个。

## 2. 架构与终端安排

运行时建议使用三个终端：

1. 工作站终端：运行模型服务。
2. G1 终端 A：运行 D455 RGB 发布器。
3. G1 终端 B：运行 JanusVLN G1 客户端。

```text
D455 -> /camera/color/image_raw -> G1 Foxy client -> HTTP /eval_janus
                                                          |
                                                          v
                                              JanusVLN model service
                                                          |
                                                          v
                                      MOVE_FORWARD / TURN_LEFT / TURN_RIGHT / STOP
                                                          |
                                                          v
                                           G1 control topic /api/sport/request
```

`--dry-run` 会保留完整的相机、HTTP 和动作规划流程，但在发布 FSM 或速度消息之前直接返回。因此它是默认联调方式。

## 3. 一次性环境检查

### 3.1 工作站

工作站应已有 `janusvln` Conda 环境、模型权重与 GPU 依赖。检查模型服务是否可访问：

```bash
curl -fsS http://127.0.0.1:5801/healthz
```

成功时会返回：

```json
{"model_loaded": true, "status": "ok"}
```

### 3.2 G1

首次在 G1 上安装客户端的轻量 Python 依赖：

```bash
cd ~/JanusVLN_G1/g1_client
python3 -m pip install --user -r requirements_g1.txt
```

启动脚本会自动加载 `/opt/ros/foxy/setup.bash`，以及默认的 Unitree workspace：

```text
~/unitree_ros2/cyclonedds_ws/install/local_setup.bash
```

如果实际 workspace 路径不同，在启动命令前设置：

```bash
export UNITREE_ROS_SETUP=/实际路径/install/local_setup.bash
```

检查 Unitree 消息包与关键话题：

```bash
source /opt/ros/foxy/setup.bash
ros2 pkg prefix unitree_api
ros2 pkg prefix unitree_go
ros2 topic info /lf/odommodestate
ros2 topic info /api/sport/request
```

检查 G1 到工作站的模型服务网络：

```bash
curl -fsS --connect-timeout 5 http://192.168.0.170:5801/healthz
ip route get 192.168.0.170
```

当前已验证的 CycloneDDS 接口为 `eth0`。如机器人网络结构改变，以 `ip route get` 中的 `dev` 字段为准，并改用对应接口名。

## 4. 启动模型服务

在工作站运行。推荐以前台方式启动，以便直接观察模型加载与推理日志：

```bash
cd /home/ubuntu/JanusVLN
conda activate janusvln

bash scripts/realworld/run_janusvln_server.sh \
  --model-path /home/ubuntu/model/JanusVLN_Extra \
  --device cuda:0
```

等待出现服务已监听的提示后，在另一个工作站终端检查：

```bash
curl -fsS http://127.0.0.1:5801/healthz
```

如果此前已后台启动过服务，先检查 5801，避免误以为服务未启动：

```bash
ss -ltnp '( sport = :5801 )'
```

不要在已运行服务的情况下再次启动第二个 `/eval_janus` 服务。

## 5. 启动 D455 相机

在 G1 的终端 A 执行：

```bash
ssh unitree@192.168.0.225
cd ~/JanusVLN_G1/g1_client

D455_BACKEND=opencv \
D455_VIDEO_DEVICE=/dev/video4 \
bash run_d455_camera.sh
```

该机的 Tegra ARM64 环境默认使用 OpenCV/V4L2 后端，将 D455 RGB 发布为：

```text
/camera/color/image_raw
编码：rgb8
分辨率：640x480
```

在另一个 G1 终端检查相机话题：

```bash
source /opt/ros/foxy/setup.bash
ros2 topic info /camera/color/image_raw
```

### D455 设备节点变化

重新插拔后，D455 的 RGB 节点可能不再是 `/dev/video4`。检查并确认 RGB 节点：

```bash
v4l2-ctl --list-devices
v4l2-ctl -d /dev/video4 --all
```

将实际 RGB 节点替换到 `D455_VIDEO_DEVICE`。当前已验证 `/dev/video4` 为 D455 的 640x480 YUYV RGB 流。

## 6. 首次完整 dry-run（必须执行）

保持模型服务和相机发布器运行，在 G1 的终端 B 执行：

```bash
ssh unitree@192.168.0.225
cd ~/JanusVLN_G1/g1_client

UNITREE_DDS_INTERFACE=eth0 \
bash run_g1_client.sh \
  --server-url http://192.168.0.170:5801/eval_janus \
  --instruction "向前走到椅子旁边并停止。" \
  --dry-run \
  --max-steps 20
```

确认以下日志均出现后，说明相机、网络、模型服务与客户端连接正常：

```text
JanusVLN G1 client ready: RGB=/camera/color/image_raw ...
Executing MOVE_FORWARD / TURN_LEFT / TURN_RIGHT ...
```

在 `--dry-run` 模式中，`Executing` 只表示客户端计算了目标；不会向 Unitree 发布运动请求。

## 7. 真实运行前的安全检查

仅在以下条件全部满足时，才可由现场授权操作员进行真实运行：

- 已完成并检查过同一配置下的 dry-run。
- 机器人处于空旷、平整、受监督的区域。
- 急停和示教器可立即操作。
- 机器人已由示教器置于站立和 locomotion 模式。
- 现场人员确认 D455 画面、里程计、网络和模型输出合理。
- 已设置保守的步数、线速度、角速度和指令内容。

真实运行使用与 dry-run 相同的命令，但移除 `--dry-run`。`--init-robot` 会执行 Damp、StandUp 与 locomotion FSM 序列，除非现场操作员明确需要且已确认安全，否则不要使用。

按 `Ctrl+C` 会触发客户端停止流程并清除当前目标；如机器人行为异常，优先使用硬件急停或示教器停止，不要等待网络或程序响应。

## 8. 常用参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--server-url` | 必填 | 必须是 `http://192.168.0.170:5801/eval_janus` |
| `--instruction` | 必填 | 导航自然语言指令 |
| `--dry-run` | 关闭 | 加上后禁止发布 Unitree FSM 或速度命令 |
| `--max-steps` | `80` | 最大模型决策步数 |
| `--forward-step` | `0.25` | 单次前进目标距离，单位米 |
| `--turn-degrees` | `15` | 单次转向目标角度，单位度 |
| `--max-v` | `0.25` | 最大线速度，单位 m/s |
| `--max-w` | `0.35` | 最大角速度，单位 rad/s |
| `--rgb-topic` | `/camera/color/image_raw` | RGB 输入话题 |
| `--odom-topic` | `/lf/odommodestate` | G1 里程计话题 |
| `--control-topic` | `/api/sport/request` | Unitree 控制话题 |
| `--init-robot` | 关闭 | 发送机器人初始化 FSM；仅在授权和安全条件满足时使用 |

## 9. 运行记录与实验报告

每次客户端运行都会生成：

```text
~/JanusVLN_G1/g1_client/logs/run_YYYYMMDD_HHMMSS/
├── actions.jsonl
├── meta.json
└── rgb/
```

文件说明：

- `actions.jsonl`：每一步模型响应、执行动作、目标、时间和 HTTP 延迟。
- `meta.json`：指令、服务地址、开始/结束时间、总步数与停止原因。
- `rgb/`：发送给模型服务的每一步 RGB 图像。

为某一次运行生成独立 HTML 实验报告：

```bash
cd ~/JanusVLN_G1
python3 g1_client/tools/generate_experiment_report.py \
  --run-dir g1_client/logs/run_20260623_163606
```

输出路径：

```text
g1_client/logs/run_20260623_163606/report/index.html
```

报告为单文件、离线可打开，包含导航指令、每一步 RGB、模型动作、实际执行动作、HTTP 延迟和有效性状态。常用自定义选项：

```bash
python3 g1_client/tools/generate_experiment_report.py \
  --run-dir g1_client/logs/运行目录 \
  --per-page 6 \
  --title "自定义实验名称"
```

## 10. 正常停止

| 组件 | 停止方式 |
| --- | --- |
| G1 客户端 | 在客户端终端按 `Ctrl+C` |
| D455 发布器 | 在相机终端按 `Ctrl+C` |
| 前台模型服务 | 在工作站服务终端按 `Ctrl+C` |
| 后台模型服务 | 先用 `ss -ltnp '( sport = :5801 )'` 找到 PID，再执行 `kill <PID>` |

停止 G1 客户端后可检查没有残留进程：

```bash
pgrep -af 'http_janusvln_client_g1.py|run_g1_client.sh'
```

## 11. 故障排查

### 11.1 `HTTP inference failed` 或 502

1. 检查工作站服务：

   ```bash
   curl -fsS http://192.168.0.170:5801/healthz
   ```

2. 确认 URL 只有一个 `http://`：

   ```text
   正确：http://192.168.0.170:5801/eval_janus
   错误：http://http://192.168.0.170:5801/eval_janus
   ```

3. 确认未误连 `/eval_dual`。

### 11.2 相机未检测到或没有图像

```bash
lsusb | grep -i -E 'intel|realsense'
rs-enumerate-devices
lsusb -t
v4l2-ctl --list-devices
```

对于 D455 的 `UVCIOC_CTRL_QUERY`、`Protocol error` 或内核 `uvcvideo ... -71` 错误：

1. 拔掉 D455，等待 10 秒后重新插入。
2. 优先使用直连 G1 的 USB 3.x 端口与合格数据线，避免无源 Hub。
3. 重新检查 `rs-enumerate-devices` 和 `/dev/video*`。

当前设备即使以 USB 2.1 枚举也可用于 640x480 RGB 推理；若需要稳定深度流或更高带宽，应恢复 USB 3.x 连接。

### 11.3 等待 RGB 或 odom

```bash
ros2 topic info /camera/color/image_raw
ros2 topic info /lf/odommodestate
ros2 topic list | sort
```

若现场话题名不同，使用 `--rgb-topic`、`--odom-topic` 或 `--control-topic` 覆盖默认值。不要修改模型服务端来适应 topic 名。

### 11.4 Unitree ROS workspace 找不到

明确指定 workspace：

```bash
export UNITREE_ROS_SETUP=/实际路径/install/local_setup.bash
bash run_g1_client.sh --help
```

该项目避免加载 `~/unitree_ros2/setup.sh`，因为该脚本可能混入 ROS Noetic 环境。

### 11.5 CycloneDDS 接口不正确

```bash
ip route get 192.168.0.170
```

将路由中的网卡用于启动命令：

```bash
UNITREE_DDS_INTERFACE=eth0 bash run_g1_client.sh --help
```

## 12. 文件索引

| 文件 | 作用 |
| --- | --- |
| `scripts/realworld/http_janusvln_server.py` | 工作站 `/eval_janus` 模型服务 |
| `scripts/realworld/run_janusvln_server.sh` | 工作站服务启动脚本 |
| `g1_client/run_g1_client.sh` | G1 Foxy 客户端启动脚本 |
| `g1_client/http_janusvln_client_g1.py` | G1 相机、HTTP、动作与安全逻辑 |
| `g1_client/run_d455_camera.sh` | D455 启动脚本；默认 OpenCV/V4L2 后端 |
| `g1_client/d455_rgb_publisher.py` | Tegra ARM64 的 D455 RGB 发布器 |
| `g1_client/ros_foxy_env.sh` | Foxy 与 Unitree ROS workspace 加载逻辑 |
| `g1_client/dds_interface.sh` | CycloneDDS 网卡配置 |
| `g1_client/tools/generate_experiment_report.py` | 运行记录 HTML 报告生成器 |

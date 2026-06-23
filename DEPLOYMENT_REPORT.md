# JanusVLN G1 D455 相机修复与全链路联调报告 (Final)

**日期**: 2026-06-23
**工作站**: 192.168.0.170 (ubuntu-ThinkStation-P3-Tower-Gen-2)
**G1 机器人**: 192.168.0.225 (NVIDIA Jetson/Tegra, Ubuntu 20.04, ROS 2 Foxy)
**相机**: Intel RealSense D455 (S/N: 339522301136, FW: 05.17.00.10)
**模型服务**: POST /eval_janus @ :5801

---

## 一、D455 硬件状态

### USB 连接
```
Bus 001 Device 005: ID 8086:0b5c Intel Corp. Intel(R) RealSense(TM) Depth Camera 455
Bus: USB 2.0 High-Speed (480 Mbps) via USB 2.0 Hub
Driver: uvcvideo
```

| 属性 | 值 |
|------|-----|
| 序列号 | **339522301136** |
| 固件版本 | **05.17.00.10**（未升级） |
| USB 路径 | usb-3610000.xhci-3 |
| /dev/video* | video0–video5 全部就绪 |

### V4L2 RGB 流参数
| 设备 | 格式 | 分辨率 | 帧率 |
|------|------|--------|------|
| /dev/video4 | YUYV (RGB) | 640x480 | 30 fps |

---

## 二、相机驱动

### 运行中进程
```
d455_rgb_publisher.py (PID 99817, CPU 68.7%)
  --video_device=/dev/video4 --width=640 --height=480 --fps=30
```

### ROS 话题
| 话题 | 类型 | 编码 | 分辨率 |
|------|------|------|--------|
| `/camera/color/image_raw` | sensor_msgs/Image | rgb8 | 640x480 |

---

## 三、全链路联调测试结果

### 3.1 模型服务 ✅
```
GET /healthz → {"model_loaded": true, "status": "ok"}
Port: 5801, PID: 3192196
```

### 3.2 真实相机帧推理 ✅
```
Frame 1: action=TURN_LEFT,  valid=True, JPEG=65446 bytes
Frame 2: action=TURN_RIGHT, valid=True, history_frames=2
Frame 3: action=TURN_RIGHT, valid=True, history_frames=3
```

### 3.3 全链路 G1 客户端 dry-run ✅
```
10 步执行完成，全部使用真实 D455 RGB 帧：

Step 1:  TURN_LEFT   [310ms latency]
Step 2:  TURN_RIGHT  [361ms latency]
Step 3:  TURN_RIGHT  [503ms latency]
Step 4:  TURN_RIGHT  [536ms latency]
Step 5:  TURN_LEFT   [733ms latency]
Step 6:  TURN_LEFT   [~500ms]
Step 7:  TURN_LEFT   [~500ms]
Step 8:  TURN_LEFT   [~500ms]
Step 9:  TURN_LEFT   [~500ms]
Step 10: TURN_LEFT   [~500ms]

停止原因: max_steps (符合预期)
推理延迟: 310–733ms (模型推理 + 网络往返)
全部 valid=True
```

### 3.4 日志记录 ✅
```
日志目录: ~/JanusVLN_G1/g1_client/logs/run_20260623_172408/
  meta.json       — 运行元数据
  actions.jsonl   — 10 步完整动作记录
  rgb/            — 10 帧 JPEG (000001.jpg–000010.jpg)
```

---

## 四、修改的文件

### 4.1 `g1_client/run_d455_camera.sh`
- 双后端支持：OpenCV V4L2（默认，适配 Tegra）+ realsense
- 可配置参数：`D455_BACKEND`, `D455_VIDEO_DEVICE`, `D455_IMAGE_WIDTH/HEIGHT`, `D455_FRAME_RATE`
- 默认 640x480@30fps

### 4.2 `g1_client/d455_rgb_publisher.py`（新增）
- OpenCV 直接 V4L2 读取 /dev/video4
- 发布到 `/camera/color/image_raw`（BEST_EFFORT QoS, rgb8）
- 自动 YUYV→RGB 转换

### 4.3 新增安装
```bash
sudo apt install -y ros-foxy-v4l2-camera  # v0.5.0 (备选方案)
```

### 4.4 未修改的文件
- `http_janusvln_client_g1.py` — 无修改
- `ros_foxy_env.sh` — 无修改
- `dds_interface.sh` — 无修改
- `run_g1_client.sh` — 无修改
- `run_logger.py` — 无修改

---

## 五、安全合规

| 要求 | 状态 |
|------|------|
| 未更新 D455 固件 | ✅ (FW 05.17.00.10) |
| 仅使用 `/eval_janus` | ✅ |
| `--dry-run` 始终启用 | ✅ |
| 未使用 `--init-robot` | ✅ |
| 未发送实际机器人运动 | ✅ (所有速度/FSM 命令被 dry-run 拦截) |
| 未执行 git reset/checkout/clean | ✅ |
| SSH 密码未写入任何文件 | ✅ |
| 模型权重未修改 | ✅ |

---

## 六、环境总结

| 组件 | 状态 | 详情 |
|------|------|------|
| 工作站模型服务 | ✅ | PID 3192196, :5801 |
| D455 相机 | ✅ | USB 2.0 Hub, 640x480@30fps rgb8 |
| ROS 2 Foxy | ✅ | rmw_cyclonedds_cpp, eth0 |
| unitree 包 | ✅ | unitree_api, unitree_go |
| 网络 | ✅ | 2-3ms G1↔工作站 |
| /eval_janus 推理 | ✅ | 310-733ms 延迟 |
| 全链路 dry-run | ✅ | 10 步完成，全部 valid=True |

---

## 七、启动命令

```bash
# G1 端 — 先确认相机已运行
ps aux | grep d455_rgb_publisher

# 若未运行，启动相机
cd ~/JanusVLN_G1/g1_client && bash run_d455_camera.sh

# 运行 dry-run 客户端
cd ~/JanusVLN_G1/g1_client
bash run_g1_client.sh \
  --server-url http://192.168.0.170:5801/eval_janus \
  --instruction "向前走到椅子旁边并停止。" \
  --dry-run \
  --max-steps 80
```

---

**结论：D455 通过 USB 2.0 Hub 连接后，全链路 "相机 → JanusVLN 模型服务 → G1 客户端" 已通过完整 dry-run 验证。**

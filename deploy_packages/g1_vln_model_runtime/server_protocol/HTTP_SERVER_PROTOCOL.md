# Workstation VLN Server HTTP Protocol

The G1 client sends one HTTP request per planning step.

Endpoint:

```text
POST /eval_dual
```

Recommended URL:

```text
http://<WORKSTATION_IP>:5801/eval_dual
```

## Request

The request is multipart form data.

Files:

```text
image: JPEG RGB image
depth: PNG 16-bit depth image
```

Form field:

```text
json: JSON string
```

Example `json` content:

```json
{
  "reset": true,
  "idx": -1,
  "instruction": "Move forward and stop at the glass door."
}
```

Field meaning:

```text
reset:
  true on the first request of a run. Your server should reset model memory/history.

idx:
  Request index sent by the client. The first request starts at -1 before the client increments its internal counter.

instruction:
  The VLN instruction for the current run.
```

Image details:

```text
RGB:
  The G1 client converts the ROS color image to RGB and sends JPEG.

Depth:
  The G1 client converts depth to meters internally, then sends uint16 PNG as depth_meters * 10000.
  To recover meters:

  depth_m = uint16_png.astype(float32) / 10000.0
```

## Response Option A: Discrete Actions

Return:

```json
{
  "discrete_action": [1]
}
```

Action IDs:

```text
0: STOP
1: move forward
2: turn left
3: turn right
```

Repeated action lists are allowed:

```json
{
  "discrete_action": [2, 2, 2, 2]
}
```

The current G1 client treats `[0]` as an explicit STOP command and sends zero velocity.

## Response Option B: Local Trajectory

Return:

```json
{
  "trajectory": [
    [0.0, 0.0, 0.0],
    [0.1, 0.0, 0.0],
    [0.2, 0.0, 0.0],
    [0.3, 0.0, 0.0],
    [0.4, 0.0, 0.0]
  ],
  "pixel_goal": [320, 240]
}
```

Trajectory requirements:

```text
Coordinate frame:
  Robot local frame at the current observation.

Shape:
  List of [x, y, yaw] points. The current client uses x/y for MPC and ignores yaw.

Length:
  Must contain more than 4 points. The client skips the first 3 points and uses the remaining path for MPC.

pixel_goal:
  Optional, used only for logging/debugging.
```

## Failure Behavior

If your server cannot produce a valid action, prefer returning STOP:

```json
{
  "discrete_action": [0]
}
```

Avoid returning malformed JSON or empty responses during a real run.

import argparse
import json
import time

import numpy as np
from flask import Flask, jsonify, request
from PIL import Image


app = Flask(__name__)
model_state = {"step": 0}


def run_vln_model(rgb, depth_m, instruction, reset=False):
    """Replace this function with your VLN model inference.

    Args:
        rgb: HxWx3 uint8 RGB numpy array.
        depth_m: HxW float32 depth in meters.
        instruction: navigation instruction string.
        reset: true on the first request of a run.

    Returns one of:
        {"discrete_action": [0]}
        {"discrete_action": [1]}
        {"discrete_action": [2, 2, 2, 2]}
        {"discrete_action": [3, 3, 3, 3]}
        {"trajectory": [[x, y, yaw], ...], "pixel_goal": [x, y]}
    """
    if reset:
        model_state["step"] = 0
    model_state["step"] += 1

    # Safe placeholder: stop immediately until your model is wired in.
    return {"discrete_action": [0]}


@app.route("/eval_dual", methods=["POST"])
def eval_dual():
    start = time.time()
    image_file = request.files["image"]
    depth_file = request.files["depth"]
    payload = json.loads(request.form["json"])

    rgb = np.asarray(Image.open(image_file.stream).convert("RGB"))
    depth_uint16 = np.asarray(Image.open(depth_file.stream).convert("I"))
    depth_m = depth_uint16.astype(np.float32) / 10000.0

    output = run_vln_model(
        rgb=rgb,
        depth_m=depth_m,
        instruction=payload.get("instruction", ""),
        reset=bool(payload.get("reset", False)),
    )
    print(f"idx={payload.get('idx')} reset={payload.get('reset')} cost={time.time() - start:.3f}s output={output}")
    return jsonify(output)


def parse_args():
    parser = argparse.ArgumentParser(description="Minimal G1 VLN HTTP server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5801)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    app.run(host=args.host, port=args.port)

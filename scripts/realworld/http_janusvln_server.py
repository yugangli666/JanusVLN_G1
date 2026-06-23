#!/usr/bin/env python3
"""HTTP inference service for running JanusVLN from a G1 robot client.

The service deliberately has a small, explicit protocol: the robot uploads the
latest RGB frame and the server returns one of four discrete actions.  It is a
single-robot service because JanusVLN retains VGGT temporal state between
frames.
"""

import argparse
import io
import json
import re
import sys
import threading
from collections import deque
from pathlib import Path

from flask import Flask, jsonify, request
from PIL import Image


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


ACTIONS = ("MOVE_FORWARD", "TURN_LEFT", "TURN_RIGHT", "STOP")
SYSTEM_PROMPT = (
    "You are a visual language navigation model, and your should go to the "
    "locations to complete the given task. Compare the observation and "
    "instruction to infer your current progress, and then select the correct "
    "direction from the candidates to go to the target location and finish "
    "the task."
)


def normalize_action(text):
    """Return a safe canonical action and whether the model output was clear."""
    normalized = (text or "").upper().replace("-", "_").replace(" ", "_")
    matches = []
    for action in ACTIONS:
        match = re.search(rf"(?<![A-Z]){action}(?![A-Z])", normalized)
        if match:
            matches.append((match.start(), action))
    if len(matches) != 1:
        return "STOP", False
    return matches[0][1], True


class JanusVLNPolicy:
    def __init__(self, model_path, device, attn_implementation, vggt_model_path=None):
        import torch
        from transformers import AutoConfig, AutoProcessor, AutoTokenizer
        from qwen_vl.model.modeling_qwen2_5_vl import Qwen2_5_VLForConditionalGenerationForJanusVLN

        self.torch = torch
        self.device = device
        config = AutoConfig.from_pretrained(model_path)
        model_kwargs = {
            "config": config,
            "torch_dtype": torch.bfloat16,
            "device_map": {"": device},
            "attn_implementation": attn_implementation,
            "mode": "evaluation",
        }
        if vggt_model_path:
            model_kwargs["vggt_model_path"] = vggt_model_path
        self.model = Qwen2_5_VLForConditionalGenerationForJanusVLN.from_pretrained(
            model_path, **model_kwargs
        ).eval()
        self.tokenizer = AutoTokenizer.from_pretrained(model_path, padding_side="left")
        self.processor = AutoProcessor.from_pretrained(
            model_path,
            max_pixels=1605632,
            min_pixels=28 * 28,
            padding_side="left",
        )
        self.reset()

    def reset(self):
        # Both caches belong to the previous instruction/frame sequence.
        self.model.past_key_values_vggt = None
        self.model.rope_deltas = None

    def predict(self, observations, instruction, max_new_tokens=24):
        from qwen_vl_utils import extract_vision_info
        from qwen_vl.model.vggt.utils.load_fn import load_and_preprocess_images

        context = (
            "These images are your historical observations and your current observation.\n"
            f"Your task is to {instruction}\n"
            "You should take one of the following actions:\n"
            "MOVE_FORWARD\nTURN_LEFT\nTURN_RIGHT\nSTOP."
        )
        content = [{"type": "image", "image": image} for image in observations]
        content.append({"type": "text", "text": context})
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ]
        text = self.processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)

        patch_size = self.processor.image_processor.patch_size
        merge_size = self.processor.image_processor.merge_size
        vision_info = extract_vision_info(messages)
        image_inputs = []
        current_vggt_image = None
        for item in vision_info:
            image = item.get("image")
            if not isinstance(image, Image.Image):
                raise ValueError(f"Unsupported image input: {type(image)!r}")
            processed = load_and_preprocess_images([image])[0]
            _, height, width = processed.shape
            height -= (height // patch_size) % merge_size * patch_size
            width -= (width // patch_size) % merge_size * patch_size
            processed = processed[:, :height, :width]
            image_inputs.append(processed)
            current_vggt_image = processed

        if current_vggt_image is None:
            raise ValueError("At least one RGB image is required")
        inputs = self.processor(
            text=[text],
            images=image_inputs,
            videos=None,
            padding=True,
            return_tensors="pt",
            do_rescale=False,
        )
        inputs["images_vggt"] = [current_vggt_image.unsqueeze(0).to(self.device)]
        inputs = inputs.to(self.device)

        with self.torch.inference_mode():
            generated = self.model.generate(
                **inputs,
                eos_token_id=self.tokenizer.eos_token_id,
                pad_token_id=self.tokenizer.pad_token_id,
                do_sample=False,
                num_beams=1,
                max_new_tokens=max_new_tokens,
            )
        generated_ids = generated[:, inputs.input_ids.shape[1] :]
        return self.processor.batch_decode(
            generated_ids, skip_special_tokens=True, clean_up_tokenization_spaces=False
        )[0]


app = Flask(__name__)
policy = None
history = deque()
active_session = None
inference_lock = threading.Lock()
args = None


def selected_history():
    frames = list(history)
    if len(frames) <= args.num_history + 1:
        return frames
    # Keep the first-to-current temporal coverage used by the offline evaluator.
    import numpy as np

    indices = np.linspace(0, len(frames) - 1, args.num_history + 1, dtype=int)
    return [frames[index] for index in indices]


@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok", "model_loaded": policy is not None})


@app.post("/eval_janus")
def eval_janus():
    global active_session
    if policy is None:
        return jsonify({"error": "model is not loaded"}), 503
    image_file = request.files.get("image")
    if image_file is None:
        return jsonify({"error": "multipart field 'image' is required"}), 400
    try:
        payload = json.loads(request.form.get("json", "{}"))
    except json.JSONDecodeError as exc:
        return jsonify({"error": f"invalid json form field: {exc}"}), 400

    instruction = str(payload.get("instruction", "")).strip()
    if not instruction:
        return jsonify({"error": "instruction is required"}), 400
    session_id = str(payload.get("session_id", "default"))
    reset = bool(payload.get("reset", False))
    try:
        image = Image.open(io.BytesIO(image_file.read())).convert("RGB")
    except Exception as exc:
        return jsonify({"error": f"invalid RGB image: {exc}"}), 400

    with inference_lock:
        if active_session is not None and active_session != session_id and not reset:
            return jsonify({"error": "server is already used by another active G1 session"}), 409
        if reset or active_session != session_id:
            active_session = session_id
            history.clear()
            policy.reset()
        history.append(image)
        while len(history) > args.history_buffer_size:
            history.popleft()
        frames = selected_history()
        try:
            raw_output = policy.predict(frames, instruction, args.max_new_tokens)
        except Exception as exc:
            # Return an explicit stop so that a client can fail closed.
            return jsonify({"action": "STOP", "valid": False, "error": str(exc)}), 500

    action, valid = normalize_action(raw_output)
    return jsonify(
        {
            "action": action,
            "valid": valid,
            "raw_output": raw_output,
            "history_frames": len(frames),
            "session_id": session_id,
        }
    )


def parse_args():
    parser = argparse.ArgumentParser(description="Serve JanusVLN discrete navigation actions over HTTP.")
    parser.add_argument("--model-path", required=True, help="JanusVLN checkpoint directory or model identifier")
    parser.add_argument("--vggt-model-path", default=None, help="Optional separate VGGT checkpoint directory")
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--attn-implementation", default="flash_attention_2")
    parser.add_argument("--num-history", type=int, default=8)
    parser.add_argument("--history-buffer-size", type=int, default=64)
    parser.add_argument("--max-new-tokens", type=int, default=24)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5801)
    return parser.parse_args()


def main():
    global args, policy
    args = parse_args()
    if args.num_history < 0 or args.history_buffer_size < 1:
        raise ValueError("history sizes must be non-negative / positive")
    print(f"Loading JanusVLN from {args.model_path} on {args.device} ...", flush=True)
    policy = JanusVLNPolicy(
        args.model_path, args.device, args.attn_implementation, args.vggt_model_path
    )
    print(f"Serving /eval_janus on http://{args.host}:{args.port}", flush=True)
    app.run(host=args.host, port=args.port, threaded=False)


if __name__ == "__main__":
    main()

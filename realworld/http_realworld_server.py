import argparse
import cgi
import json
import os
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import torch
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
for path in (str(REPO_ROOT), str(SRC_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from janusvln_realworld import JanusVLNRealWorldPolicy


DEFAULT_INSTRUCTION = (
    "Walk straight ahead, go past the dark cabinet, then stop at the glass door."
)


def parse_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def dtype_from_name(name):
    normalized = str(name).lower()
    if normalized in {"bf16", "bfloat16"}:
        return torch.bfloat16
    if normalized in {"fp16", "float16", "half"}:
        return torch.float16
    if normalized in {"fp32", "float32"}:
        return torch.float32
    raise ValueError(f"Unsupported dtype: {name}")


def load_font(size):
    for font_path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(font_path):
            return ImageFont.truetype(font_path, size)
    return ImageFont.load_default()


class RealWorldServerState:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.request_idx = 0
        self.run_dir = None
        self.policy = JanusVLNRealWorldPolicy(
            model_path=args.model_path,
            device=args.device,
            num_history=args.num_history,
            torch_dtype=dtype_from_name(args.dtype),
            attn_implementation=args.attn_implementation,
            max_new_tokens=args.max_new_tokens,
        )

    def reset_run(self):
        self.policy.reset()
        self.request_idx = 0
        self.run_dir = None
        if self.args.save_images:
            run_name = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.run_dir = Path(self.args.output_dir) / run_name
            self.run_dir.mkdir(parents=True, exist_ok=True)

    def maybe_save_image(self, image, payload):
        if not self.args.save_images or self.run_dir is None:
            return None

        annotated = image.convert("RGB").copy()
        draw = ImageDraw.Draw(annotated)
        font = load_font(18)
        lines = [
            f"frame: {self.request_idx}",
            f"step: {payload.get('step_id')}",
            f"action: {payload.get('action_name')} {payload.get('action')}",
            f"raw: {payload.get('raw_output', '')[:80]}",
        ]
        padding = 8
        line_height = 24
        width = max(draw.textlength(line, font=font) for line in lines) + padding * 2
        height = line_height * len(lines) + padding * 2
        draw.rectangle((8, 8, 8 + width, 8 + height), fill=(0, 0, 0))
        y = 8 + padding
        for line in lines:
            draw.text((8 + padding, y), line, fill=(255, 255, 255), font=font)
            y += line_height

        output_path = self.run_dir / f"rgb_{self.request_idx:06d}.jpg"
        annotated.save(output_path, quality=95)
        return str(output_path)

    def evaluate(self, image_stream, json_data, depth_stream=None):
        data = json.loads(json_data or "{}")
        image = Image.open(image_stream).convert("RGB")
        # Depth is accepted for InternNav protocol compatibility; this JanusVLN policy uses RGB history.
        _ = depth_stream
        instruction = data.get("instruction") or self.args.default_instruction
        reset = parse_bool(data.get("reset", False))

        with self.lock:
            if reset:
                self.reset_run()
                print(f"[SERVER] reset policy; instruction: {instruction}", flush=True)

            self.request_idx += 1
            start = time.time()
            payload = self.policy.step(image, instruction)
            action = payload.get("action", payload.get("discrete_action", [0]))
            if isinstance(action, int):
                action = [action]
            payload["action"] = action
            payload["discrete_action"] = list(action)
            payload["latency_sec"] = round(time.time() - start, 4)
            payload["request_idx"] = self.request_idx
            payload["image_path"] = self.maybe_save_image(image, payload)

        print(
            "[SERVER] "
            f"idx={payload['request_idx']} step={payload['step_id']} "
            f"action={payload['action_name']} raw={payload['raw_output']!r} "
            f"latency={payload['latency_sec']:.3f}s",
            flush=True,
        )
        return payload


def make_handler(state):
    class RealWorldRequestHandler(BaseHTTPRequestHandler):
        def _send_json(self, status_code, payload):
            response = json.dumps(payload).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def do_GET(self):
            if self.path == "/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "model_path": state.args.model_path,
                        "step_id": state.policy.step_id,
                        "terminated": state.policy.terminated,
                    },
                )
            elif self.path in {"/eval_vln", "/eval_dual"}:
                self._send_json(405, {"error": "Method Not Allowed. Use POST."})
            else:
                self._send_json(404, {"error": "Not Found"})

        def do_POST(self):
            if self.path not in {"/eval_vln", "/eval_dual"}:
                self._send_json(404, {"error": "Not Found"})
                return

            try:
                form = cgi.FieldStorage(
                    fp=self.rfile,
                    headers=self.headers,
                    environ={
                        "REQUEST_METHOD": "POST",
                        "CONTENT_TYPE": self.headers.get("Content-Type"),
                    },
                )
                if "image" not in form or "json" not in form:
                    self._send_json(400, {"error": "Missing image or json field"})
                    return

                depth_stream = form["depth"].file if "depth" in form else None
                result = state.evaluate(form["image"].file, form["json"].value, depth_stream=depth_stream)
                self._send_json(200, result)
            except Exception as exc:
                print(f"[SERVER] error: {exc}", flush=True)
                self._send_json(500, {"error": str(exc)})

        def log_message(self, fmt, *args):
            print(f"[HTTP] {self.address_string()} - {fmt % args}", flush=True)

    return RealWorldRequestHandler


def parse_args():
    parser = argparse.ArgumentParser(description="JanusVLN real-world HTTP server")
    parser.add_argument(
        "--model-path",
        default=os.environ.get("JANUSVLN_MODEL_PATH", "/home/ubuntu/model/JanusVLN_Extra"),
        help="Path to the JanusVLN model checkpoint.",
    )
    parser.add_argument("--host", default=os.environ.get("JANUSVLN_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("JANUSVLN_PORT", "5801")))
    parser.add_argument("--device", default=os.environ.get("JANUSVLN_DEVICE", "cuda:0"))
    parser.add_argument("--dtype", default=os.environ.get("JANUSVLN_DTYPE", "bf16"))
    parser.add_argument("--attn-implementation", default="flash_attention_2")
    parser.add_argument("--num-history", type=int, default=8)
    parser.add_argument("--max-new-tokens", type=int, default=24)
    parser.add_argument("--default-instruction", default=DEFAULT_INSTRUCTION)
    parser.add_argument("--save-images", action="store_true", help="Save annotated inference frames.")
    parser.add_argument("--output-dir", default="realworld_runs")
    return parser.parse_args()


def main():
    args = parse_args()
    print(f"[SERVER] loading model: {args.model_path}", flush=True)
    print(
        f"[SERVER] device={args.device}, dtype={args.dtype}, "
        f"num_history={args.num_history}",
        flush=True,
    )
    state = RealWorldServerState(args)
    state.reset_run()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(state))
    print(f"[SERVER] serving /eval_dual on http://{args.host}:{args.port}", flush=True)
    print(f"[SERVER] compatibility endpoint: http://{args.host}:{args.port}/eval_vln", flush=True)
    print(f"[SERVER] health check: http://{args.host}:{args.port}/health", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("[SERVER] shutdown requested", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

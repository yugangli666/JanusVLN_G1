"""Small, dependency-light run logger for G1 real-world trials."""

import json
import socket
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image


def _timestamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class RunLogger:
    def __init__(self, root, instruction, server_url):
        self.step = 0
        run_id = datetime.now().strftime("run_%Y%m%d_%H%M%S")
        base = Path(root).expanduser()
        self.run_dir = base / run_id
        suffix = 1
        while self.run_dir.exists():
            self.run_dir = base / f"{run_id}_{suffix:02d}"
            suffix += 1
        (self.run_dir / "rgb").mkdir(parents=True, exist_ok=False)
        self.actions_file = (self.run_dir / "actions.jsonl").open("a", encoding="utf-8")
        self.meta_path = self.run_dir / "meta.json"
        self.meta = {
            "run_id": self.run_dir.name,
            "start_time": _timestamp(),
            "end_time": None,
            "instruction": instruction,
            "server_url": server_url,
            "robot": "Unitree G1",
            "camera": "RealSense RGB topic",
            "hostname": socket.gethostname(),
            "python": sys.version,
            "total_steps": 0,
            "stop_reason": None,
        }
        self._write_meta()
        print(f"[LOG] Run data: {self.run_dir}")

    def log_step(self, image, response, command, latency_ms):
        self.step += 1
        image_path = self.run_dir / "rgb" / f"{self.step:06d}.jpg"
        Image.fromarray(np.asarray(image, dtype=np.uint8)).convert("RGB").save(image_path, quality=95)
        record = {
            "step": self.step,
            "timestamp": _timestamp(),
            "rgb_path": image_path.relative_to(self.run_dir).as_posix(),
            "server_response": response,
            "executed_command": command,
            "latency_ms": latency_ms,
        }
        self.actions_file.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.actions_file.flush()
        self.meta["total_steps"] = self.step
        self._write_meta()

    def finalize(self, reason):
        self.meta["end_time"] = _timestamp()
        self.meta["stop_reason"] = reason
        self._write_meta()
        self.actions_file.close()

    def _write_meta(self):
        self.meta_path.write_text(json.dumps(self.meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

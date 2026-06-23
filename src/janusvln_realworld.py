import base64
import copy
import re
from io import BytesIO
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from PIL import Image
from qwen_vl_utils import extract_vision_info
from transformers import AutoConfig, AutoProcessor, AutoTokenizer

from qwen_vl.model.modeling_qwen2_5_vl import (
    Qwen2_5_VLForConditionalGenerationForJanusVLN,
)
from qwen_vl.model.vggt.utils.load_fn import load_and_preprocess_images


MIN_PIXELS: int = 28 * 28
MAX_PIXELS: int = 1605632

ACTION_TO_ID = {
    "STOP": 0,
    "MOVE_FORWARD": 1,
    "TURN_LEFT": 2,
    "TURN_RIGHT": 3,
}

_ACTION_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("MOVE_FORWARD", re.compile(r"\b(MOVE[\s_]*FORWARD|FORWARD|GO[\s_]*STRAIGHT)\b")),
    ("TURN_LEFT", re.compile(r"\b(TURN[\s_]*LEFT|LEFT)\b")),
    ("TURN_RIGHT", re.compile(r"\b(TURN[\s_]*RIGHT|RIGHT)\b")),
    ("STOP", re.compile(r"\b(STOP|DONE|FINISH(?:ED)?)\b")),
)


def parse_action_text(text: str) -> Tuple[str, int]:
    """Parse a JanusVLN generation into the Habitat/real-world action id."""
    raw = str(text or "").strip()
    upper = raw.upper()
    if not upper:
        return "STOP", ACTION_TO_ID["STOP"]

    first_token = re.split(r"[^A-Z0-9_]+", upper, maxsplit=1)[0]
    digit_map = {"0": "STOP", "1": "MOVE_FORWARD", "2": "TURN_LEFT", "3": "TURN_RIGHT"}
    if first_token in digit_map:
        action_name = digit_map[first_token]
        return action_name, ACTION_TO_ID[action_name]

    # Prefer short lines containing a single explicit action. This handles outputs
    # such as "Action: MOVE_FORWARD" without being confused by verbose reasoning.
    for line in reversed([item.strip().upper() for item in raw.splitlines() if item.strip()]):
        line_matches = []
        for action_name, pattern in _ACTION_PATTERNS:
            if pattern.search(line):
                line_matches.append(action_name)
        if len(line_matches) == 1:
            action_name = line_matches[0]
            return action_name, ACTION_TO_ID[action_name]

    matches = []
    for action_name, pattern in _ACTION_PATTERNS:
        match = pattern.search(upper)
        if match:
            matches.append((match.start(), action_name))
    if not matches:
        return "STOP", ACTION_TO_ID["STOP"]

    _, action_name = min(matches, key=lambda item: item[0])
    return action_name, ACTION_TO_ID[action_name]


class JanusVLNInference:
    def __init__(
        self,
        pretrained: str,
        device: str = "cuda:0",
        torch_dtype: torch.dtype = torch.bfloat16,
        attn_implementation: str = "flash_attention_2",
    ):
        config = AutoConfig.from_pretrained(pretrained)
        self.model = Qwen2_5_VLForConditionalGenerationForJanusVLN.from_pretrained(
            pretrained,
            config=config,
            torch_dtype=torch_dtype,
            device_map={"": device},
            attn_implementation=attn_implementation,
            mode="evaluation",
        ).eval()
        self.tokenizer = AutoTokenizer.from_pretrained(pretrained, padding_side="left")
        self.processor = AutoProcessor.from_pretrained(
            pretrained,
            max_pixels=MAX_PIXELS,
            min_pixels=MIN_PIXELS,
            padding_side="left",
        )
        self.device = device

    def reset_memory(self) -> None:
        inner_model = getattr(self.model, "model", None)
        if inner_model is not None and hasattr(inner_model, "past_key_values_vggt"):
            inner_model.past_key_values_vggt = None

    def call_model(
        self,
        observations: Sequence[Image.Image],
        task: str,
        step_id: int,
        add_frame_index: bool = False,
        gen_kwargs: Optional[Dict] = None,
    ) -> List[str]:
        gen_kwargs = dict(gen_kwargs or {})
        messages = []
        message = [
            {
                "role": "system",
                "content": (
                    "You are a visual language navigation model, and your should go to "
                    "the locations to complete the given task. Compare the observation "
                    "and instruction to infer your current progress, and then select "
                    "the correct direction from the candidates to go to the target "
                    "location and finish the task."
                ),
            }
        ]
        context = (
            "These images are your historical observations and your current observation.\n"
            f" Your task is to {task} \n"
            " You should take one of the following actions:\n"
            " MOVE_FORWARD\n"
            " TURN_LEFT\n"
            " TURN_RIGHT\n"
            " STOP."
        )
        patch_size = self.processor.image_processor.patch_size
        merge_size = self.processor.image_processor.merge_size

        visual = observations
        if isinstance(visual, Image.Image):
            message.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "image": visual},
                        {"type": "text", "text": context},
                    ],
                }
            )
        elif isinstance(visual, (list, tuple)) and all(isinstance(v, Image.Image) for v in visual):
            image_content = []
            image_count = 0
            for image in visual:
                if add_frame_index:
                    image_content.append({"type": "text", "text": f"Frame-{image_count}: "})
                image_content.append({"type": "image", "image": image})
                image_count += 1
            message.append(
                {
                    "role": "user",
                    "content": image_content + [{"type": "text", "text": context}],
                }
            )
        else:
            message.append({"role": "user", "content": [{"type": "text", "text": context}]})

        messages.append(message)
        text = self.processor.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )

        images_vggt = []
        image_inputs = []
        for message in messages:
            vision_info = extract_vision_info(message)
            cur_images_vggt = []
            for i, ele in enumerate(vision_info):
                if "image" not in ele:
                    raise NotImplementedError("Unsupported vision info type")

                image = ele["image"]
                if isinstance(image, Image.Image):
                    pass
                elif isinstance(image, str) and "base64," in image:
                    _, base64_data = image.split("base64,", 1)
                    data = base64.b64decode(base64_data)
                    with BytesIO(data) as bio:
                        image = copy.deepcopy(Image.open(bio))
                else:
                    raise NotImplementedError(f"Unsupported image type: {type(image)}")

                image = image.convert("RGB")
                image_tensor = load_and_preprocess_images([image])[0]

                if i == len(vision_info) - 1:
                    cur_images_vggt.append(image_tensor)

                _, height, width = image_tensor.shape
                if (width // patch_size) % merge_size > 0:
                    width = width - (width // patch_size) % merge_size * patch_size
                if (height // patch_size) % merge_size > 0:
                    height = height - (height // patch_size) % merge_size * patch_size
                image_tensor = image_tensor[:, :height, :width]
                image_inputs.append(image_tensor)

            images_vggt.append(torch.stack(cur_images_vggt))

        inputs = self.processor(
            text=text,
            images=image_inputs,
            videos=None,
            padding=True,
            return_tensors="pt",
            do_rescale=False,
        )
        device = self.model.device
        inputs["images_vggt"] = [feat.to(device) for feat in images_vggt]
        inputs = inputs.to(device)

        gen_kwargs.setdefault("max_new_tokens", 24)
        gen_kwargs.setdefault("temperature", 0)
        gen_kwargs.setdefault("top_p", None)
        gen_kwargs.setdefault("num_beams", 1)

        with torch.inference_mode():
            cont = self.model.generate(
                **inputs,
                eos_token_id=self.tokenizer.eos_token_id,
                pad_token_id=self.tokenizer.pad_token_id,
                do_sample=True if gen_kwargs["temperature"] > 0 else False,
                temperature=gen_kwargs["temperature"],
                top_p=gen_kwargs["top_p"],
                num_beams=gen_kwargs["num_beams"],
                max_new_tokens=gen_kwargs["max_new_tokens"],
            )

        generated_ids_trimmed = [
            out_ids[len(in_ids) :] for in_ids, out_ids in zip(inputs.input_ids, cont)
        ]
        return self.processor.batch_decode(
            generated_ids_trimmed,
            skip_special_tokens=True,
            clean_up_tokenization_spaces=False,
        )


class JanusVLNRealWorldPolicy:
    def __init__(
        self,
        model_path: str,
        device: str = "cuda:0",
        num_history: int = 8,
        torch_dtype: torch.dtype = torch.bfloat16,
        attn_implementation: str = "flash_attention_2",
        max_new_tokens: int = 24,
    ):
        self.inference = JanusVLNInference(
            model_path,
            device=device,
            torch_dtype=torch_dtype,
            attn_implementation=attn_implementation,
        )
        self.num_history = num_history
        self.max_new_tokens = max_new_tokens
        self.rgb_history: List[Image.Image] = []
        self.step_id = 0
        self.terminated = False

    def reset(self) -> None:
        self.rgb_history = []
        self.step_id = 0
        self.terminated = False
        self.inference.reset_memory()

    def _history_window(self) -> List[Image.Image]:
        history_len = len(self.rgb_history) - 1
        if history_len <= self.num_history:
            return list(self.rgb_history)

        indices = np.linspace(0, history_len, self.num_history + 1, dtype=int)
        return [self.rgb_history[i] for i in indices]

    def step(self, image: Image.Image, instruction: str) -> Dict:
        if self.terminated:
            return {
                "action": [ACTION_TO_ID["STOP"]],
                "discrete_action": [ACTION_TO_ID["STOP"]],
                "action_name": "STOP",
                "raw_output": "",
                "step_id": self.step_id,
                "terminated": True,
            }

        image = image.convert("RGB")
        self.rgb_history.append(image)
        observations = self._history_window()
        answers = self.inference.call_model(
            observations,
            instruction,
            self.step_id,
            gen_kwargs={"max_new_tokens": self.max_new_tokens},
        )
        raw_output = answers[0] if answers else ""
        action_name, action_id = parse_action_text(raw_output)
        self.step_id += 1
        if action_id == ACTION_TO_ID["STOP"]:
            self.terminated = True

        return {
            "action": [action_id],
            "discrete_action": [action_id],
            "action_name": action_name,
            "raw_output": raw_output,
            "step_id": self.step_id,
            "terminated": self.terminated,
        }

"""Local inference for xring-ai1.0:0.8b (Qwen3.5-0.8B LoRA merged model)."""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

MODEL_CANDIDATES = [
    Path(__file__).resolve().parent.parent / "models" / "xring-ai-0.8b",
    Path(__file__).resolve().parent.parent / "models" / "Qwen3.5-0.8B",
]


class LocalEngine:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.model = None
        self.tokenizer = None
        self.loaded_from = ""

    def available(self) -> bool:
        return any((path / "config.json").exists() for path in MODEL_CANDIDATES)

    def _load(self) -> None:
        if self.model is not None:
            return
        import torch
        from transformers import AutoTokenizer, AutoModelForImageTextToText
        for path in MODEL_CANDIDATES:
            if not (path / "config.json").exists():
                continue
            self.tokenizer = AutoTokenizer.from_pretrained(str(path), trust_remote_code=True)
            self.model = AutoModelForImageTextToText.from_pretrained(
                str(path), dtype=torch.float32, trust_remote_code=True, low_cpu_mem_usage=True, use_kernels=False
            )
            self.model.eval()
            self.loaded_from = str(path)
            break
        if self.model is None:
            raise RuntimeError("xring-ai1.0:0.8b model files not found")

    def chat(self, messages: list[dict], max_tokens: int = 256, temperature: float = 0.7) -> tuple[str, dict]:
        import torch
        with self.lock:
            self._load()
            prompt = self.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
            encoded = self.tokenizer(prompt, return_tensors="pt")
            prompt_tokens = int(encoded["input_ids"].shape[1])
            with torch.no_grad():
                output = self.model.generate(
                    **encoded,
                    max_new_tokens=max(1, min(512, int(max_tokens or 256))),
                    do_sample=float(temperature or 0) > 0,
                    temperature=max(0.01, float(temperature or 0.7)),
                    top_p=0.9,
                    top_k=40,
                    repetition_penalty=1.15,
                    pad_token_id=self.tokenizer.pad_token_id or self.tokenizer.eos_token_id,
                )
            generated = output[0][prompt_tokens:]
            text = self.tokenizer.decode(generated, skip_special_tokens=True).strip()
            text = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.I)
            text = text.replace("<think>", "").replace("</think>", "").strip()
            return text, {"prompt_tokens": prompt_tokens, "completion_tokens": int(generated.shape[0])}

    def status(self) -> dict:
        return {"available": self.available(), "loaded": self.model is not None, "loaded_from": self.loaded_from}

#!/usr/bin/env python
"""LoRA trainer for the XRing 2.0 family (Qwen3.5 small models, CPU, pure PyTorch).

Profiles live in model/xring2/configs/{0.5b,0.8b,1b,coder}.json. The script:
  1. loads the configured base model (Qwen3.5-0.8B or Qwen3.5-2B) on CPU,
  2. injects LoRA adapters into the language-model Linear layers (vision tower,
     lm_head and multimodal projector are skipped and stay frozen),
  3. trains on a tier JSONL produced by build_dataset.py,
  4. merges LoRA back and saves a full HF model (vision tower retained).

Training is deliberately small/CPU-friendly: the shipped configs are for
smoke/PoC runs, not a claim of converged quality.

Usage:
  .venv\\Scripts\\python.exe model\\xring2\\train_xring2.py --profile 0.8b --steps 16 --samples 160 --max-length 192
  .venv\\Scripts\\python.exe model\\xring2\\train_xring2.py --profile 0.8b --dry-run
  .venv\\Scripts\\python.exe model\\xring2\\train_xring2.py --config model\\xring2\\configs\\0.5b.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
from pathlib import Path

import torch
import torch.nn as nn
from transformers import AutoModelForImageTextToText, AutoTokenizer

ROOT = Path(__file__).resolve().parents[2]
X2 = Path(__file__).resolve().parent
CONFIG_DIR = X2 / "configs"

PROFILES = {
    "0.5b": {
        "model_id": "xring-ai2.0:0.5b",
        "product_tier": "0.5b",
        "base_model": "models/Qwen3.5-0.8B",
        "base_model_repo": "Qwen/Qwen3.5-0.8B",
        "base_mapping_note": "Product name 0.5b maps to the smallest available Qwen3.5 instruct model, 0.8B; no Qwen3.5-0.5B exists.",
        "dataset": "model/xring2/data/xring2-basic.jsonl",
        "tier": "basic",
        "output_dir": "models/xring2/xring-ai2.0-0.5b",
        "system_prompt": "你是 XRing AI 2.0（xring-ai2.0:0.5b），一款轻量、友好的编程学习助手。请用用户使用的语言（中文/English/日本語）简洁准确地回答，代码要能直接运行。",
        "steps": 16, "samples": 256, "max_length": 192, "batch_size": 1, "grad_accum": 4,
        "lr": 1e-4, "rank": 8, "alpha": 16, "dtype": "fp32", "threads": 8, "eval_every": 4,
    },
    "0.8b": {
        "model_id": "xring-ai2.0:0.8b",
        "product_tier": "0.8b",
        "base_model": "models/Qwen3.5-0.8B",
        "base_model_repo": "Qwen/Qwen3.5-0.8B",
        "base_mapping_note": "Product name 0.8b maps to Qwen3.5-0.8B exactly.",
        "dataset": "model/xring2/data/xring2-medium.jsonl",
        "tier": "medium",
        "output_dir": "models/xring2/xring-ai2.0-0.8b",
        "system_prompt": "你是 XRing AI 2.0（xring-ai2.0:0.8b），一款擅长编程教学与代码生成的轻量 AI 助手。请用用户使用的语言（中文/English/日本語）回答，先给思路再给可运行代码。",
        "steps": 24, "samples": 512, "max_length": 256, "batch_size": 1, "grad_accum": 4,
        "lr": 1e-4, "rank": 8, "alpha": 16, "dtype": "fp32", "threads": 8, "eval_every": 4,
    },
    "1b": {
        "model_id": "xring-ai2.0:1b",
        "product_tier": "1b",
        "base_model": "models/Qwen3.5-2B",
        "base_model_repo": "Qwen/Qwen3.5-2B",
        "base_mapping_note": "Product name 1b maps to the next available Qwen3.5 instruct model, 2B; no Qwen3.5-1B exists.",
        "dataset": "model/xring2/data/xring2-most.jsonl",
        "tier": "most",
        "output_dir": "models/xring2/xring-ai2.0-1b",
        "system_prompt": "你是 XRing AI 2.0（xring-ai2.0:1b），一款覆盖 Python、JavaScript、HTML、CSS、SQL 的编程教学与代码助手。请用用户使用的语言（中文/English/日本語）回答，讲解清晰并给出可运行示例。",
        "steps": 24, "samples": 1024, "max_length": 320, "batch_size": 1, "grad_accum": 4,
        "lr": 8e-5, "rank": 8, "alpha": 16, "dtype": "bf16", "threads": 10, "eval_every": 4,
    },
    "coder": {
        "model_id": "xring-ai-coder1.0",
        "product_tier": "coder",
        "base_model": "models/Qwen3.5-2B",
        "base_model_repo": "Qwen/Qwen3.5-2B",
        "base_mapping_note": "Coder 1.0 uses Qwen3.5-2B (the largest small Qwen3.5 we can host/attempt on CPU) and the complete/all data tier.",
        "dataset": "model/xring2/data/xring2-coder.jsonl",
        "tier": "coder",
        "output_dir": "models/xring2/xring-ai-coder1.0",
        "system_prompt": "你是 XRing Coder 1.0（xring-ai-coder1.0），一款面向 Python/JavaScript/HTML/CSS/SQL 的编程助手。请用用户使用的语言（中文/English/日本語）回答，给出完整、可运行、带必要解释的代码。",
        "steps": 24, "samples": 1536, "max_length": 384, "batch_size": 1, "grad_accum": 4,
        "lr": 8e-5, "rank": 8, "alpha": 16, "dtype": "bf16", "threads": 10, "eval_every": 4,
    },
}


class LoRALinear(nn.Module):
    """Frozen base linear + trainable fp32 low-rank adapter."""

    def __init__(self, base: nn.Linear, rank: int = 8, alpha: int = 16):
        super().__init__()
        self.base = base
        for parameter in self.base.parameters():
            parameter.requires_grad_(False)
        self.lora_A = nn.Linear(base.in_features, rank, bias=False).to(torch.float32)
        self.lora_B = nn.Linear(rank, base.out_features, bias=False).to(torch.float32)
        nn.init.kaiming_uniform_(self.lora_A.weight, a=math.sqrt(5))
        nn.init.zeros_(self.lora_B.weight)
        self.scale = alpha / rank

    def forward(self, hidden_states: torch.Tensor) -> torch.Tensor:
        result = self.base(hidden_states)
        lora = self.lora_B(self.lora_A(hidden_states.float())) * self.scale
        return result + lora.to(result.dtype)


def inject_lora(model: nn.Module, rank: int, alpha: int) -> list[str]:
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    targets: list[str] = []
    for name, module in list(model.named_modules()):
        if not isinstance(module, nn.Linear):
            continue
        if any(key in name for key in ("visual", "vision", "lm_head", "multi_modal_projector", "mtp")):
            continue
        if module.in_features < 128 or module.out_features < 128:
            continue
        parts = name.split(".")
        parent = model
        for part in parts[:-1]:
            parent = getattr(parent, part)
        setattr(parent, parts[-1], LoRALinear(module, rank=rank, alpha=alpha))
        targets.append(name)
    return targets


def merge_lora(model: nn.Module) -> int:
    merged = 0
    for name, module in list(model.named_modules()):
        if not isinstance(module, LoRALinear):
            continue
        with torch.no_grad():
            delta = (module.lora_B.weight @ module.lora_A.weight) * module.scale
            module.base.weight.add_(delta.to(module.base.weight.dtype))
        parts = name.split(".")
        parent = model
        for part in parts[:-1]:
            parent = getattr(parent, part)
        setattr(parent, parts[-1], module.base)
        merged += 1
    return merged


def build_example(tokenizer, row: dict, system_prompt: str, max_length: int):
    user = (row.get("instruction") or "").strip()
    extra = (row.get("input") or "").strip()
    if extra:
        user += "\n\n补充信息 / Input:\n" + extra
    assistant = (row.get("output") or "").strip()
    if not user or not assistant:
        return None
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user},
        {"role": "assistant", "content": assistant},
    ]
    full_text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False)
    prompt_text = tokenizer.apply_chat_template(messages[:-1], tokenize=False, add_generation_prompt=True)
    full_ids = tokenizer(full_text, add_special_tokens=False)["input_ids"]
    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    if len(full_ids) > max_length:
        return None
    labels = [-100] * len(prompt_ids) + full_ids[len(prompt_ids):]
    if len(labels) != len(full_ids) or sum(1 for value in labels if value != -100) < 8:
        return None
    return {"input_ids": full_ids, "labels": labels, "assistant_tokens": sum(1 for value in labels if value != -100)}


def collate(batch: list[dict], pad_id: int):
    max_len = max(len(item["input_ids"]) for item in batch)
    input_ids, labels, attention_mask = [], [], []
    for item in batch:
        pad = max_len - len(item["input_ids"])
        input_ids.append(item["input_ids"] + [pad_id] * pad)
        labels.append(item["labels"] + [-100] * pad)
        attention_mask.append([1] * len(item["input_ids"]) + [0] * pad)
    return {
        "input_ids": torch.tensor(input_ids, dtype=torch.long),
        "labels": torch.tensor(labels, dtype=torch.long),
        "attention_mask": torch.tensor(attention_mask, dtype=torch.long),
    }


def resolve(path_text: str) -> Path:
    path = Path(path_text)
    return path if path.is_absolute() else ROOT / path


def load_config(args) -> dict:
    if args.config:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    else:
        config = dict(PROFILES[args.profile])
        config_path = CONFIG_DIR / f"{args.profile}.json"
        if config_path.exists():
            config.update(json.loads(config_path.read_text(encoding="utf-8")))
    for key in ("steps", "samples", "max_length", "batch_size", "grad_accum", "lr", "rank", "alpha",
                "seed", "eval_every", "threads", "dtype", "output_dir", "system_prompt", "dataset",
                "model_id", "base_model", "tier"):
        value = getattr(args, key, None)
        if value is not None:
            config[key] = value
    return config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", choices=sorted(PROFILES), default="0.8b")
    parser.add_argument("--config", help="explicit config JSON (overrides --profile defaults)")
    parser.add_argument("--steps", type=int)
    parser.add_argument("--samples", type=int)
    parser.add_argument("--max-length", type=int)
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--grad-accum", type=int)
    parser.add_argument("--lr", type=float)
    parser.add_argument("--rank", type=int)
    parser.add_argument("--alpha", type=int)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--threads", type=int)
    parser.add_argument("--dtype", choices=["fp32", "bf16"], help="base model compute/weight dtype on CPU (fp32 or bf16)")
    parser.add_argument("--eval-every", type=int)
    parser.add_argument("--output-dir")
    parser.add_argument("--dataset")
    parser.add_argument("--system-prompt")
    parser.add_argument("--no-export", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    config = load_config(args)

    base_model = resolve(config["base_model"])
    dataset = resolve(config["dataset"])
    output_dir = resolve(config["output_dir"])
    if not base_model.exists():
        print(f"[xring2] 缺少基础模型 {base_model}。0.8B: model/download_model.py 或从 HF 下载 Qwen/Qwen3.5-0.8B 到该目录；"
              f"2B: 下载 Qwen/Qwen3.5-2B 到 models/Qwen3.5-2B（约 4 GB bf16）。", file=sys.stderr)
        return 2
    if not dataset.exists():
        print(f"[xring2] 缺少数据 {dataset}，先运行 model/xring2/build_dataset.py", file=sys.stderr)
        return 2

    seed = int(config.get("seed", 42))
    random.seed(seed)
    torch.manual_seed(seed)
    torch.set_num_threads(max(1, int(config.get("threads", 8))))
    dtype = torch.bfloat16 if config.get("dtype") == "bf16" else torch.float32

    print(f"[xring2] profile={args.profile if not args.config else config.get('model_id')} model_id={config['model_id']} base={base_model} dtype={config['dtype']} threads={config.get('threads')}", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(str(base_model), trust_remote_code=True)
    model = AutoModelForImageTextToText.from_pretrained(
        str(base_model), dtype=dtype, trust_remote_code=True, low_cpu_mem_usage=True, use_kernels=False
    )
    model.config.use_cache = False
    model.train()
    try:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        print("[xring2] gradient checkpointing enabled", flush=True)
    except Exception as error:  # noqa: BLE001
        print(f"[xring2] gradient checkpointing unavailable: {error}", flush=True)

    targets = inject_lora(model, rank=int(config.get("rank", 8)), alpha=int(config.get("alpha", 16)))
    trainable = sum(parameter.numel() for parameter in model.parameters() if parameter.requires_grad)
    total = sum(parameter.numel() for parameter in model.parameters())
    print(f"[xring2] LoRA rank={config.get('rank')} alpha={config.get('alpha')} targets={len(targets)} trainable={trainable:,} ({trainable / total * 100:.3f}%) total={total:,}", flush=True)

    rows = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    rng = random.Random(seed)
    rng.shuffle(rows)
    limit = int(config.get("samples", 0)) or len(rows)
    rows = rows[:limit]
    examples = []
    for row in rows:
        example = build_example(tokenizer, row, config["system_prompt"], int(config.get("max_length", 256)))
        if example:
            examples.append(example)
    print(f"[xring2] data={dataset.name} rows_available={len(rows)} examples_usable={len(examples)} max_length={config.get('max_length')}", flush=True)
    if not examples:
        print("[xring2] no usable examples (increase --max-length)", file=sys.stderr)
        return 3
    if args.dry_run:
        return 0

    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=float(config.get("lr", 1e-4)), weight_decay=0.01)
    steps = int(config.get("steps", 16))
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, steps))
    order = list(range(len(examples)))
    cursor = 0
    started = time.time()
    output_dir.mkdir(parents=True, exist_ok=True)
    log_path = output_dir / "training_log.jsonl"
    log_path.write_text("", encoding="utf-8")
    record: dict = {}
    for step in range(1, steps + 1):
        step_started = time.time()
        optimizer.zero_grad(set_to_none=True)
        batch_loss = 0.0
        for _ in range(int(config.get("grad_accum", 4))):
            indices = []
            for _ in range(int(config.get("batch_size", 1))):
                if cursor >= len(order):
                    random.shuffle(order)
                    cursor = 0
                indices.append(order[cursor])
                cursor += 1
            batch = collate([examples[index] for index in indices], pad_id)
            outputs = model(**batch, use_cache=False)
            loss = outputs.loss / int(config.get("grad_accum", 4))
            loss.backward()
            batch_loss += float(loss.item())
        torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
        optimizer.step()
        scheduler.step()
        elapsed = time.time() - started
        record = {
            "step": step, "loss": round(batch_loss, 6), "lr": round(scheduler.get_last_lr()[0], 8),
            "step_seconds": round(time.time() - step_started, 2), "elapsed_seconds": round(elapsed, 1),
            "samples_seen": step * int(config.get("batch_size", 1)) * int(config.get("grad_accum", 4)),
        }
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"[xring2] step {step}/{steps} loss={batch_loss:.4f} step={record['step_seconds']}s elapsed={elapsed:.0f}s", flush=True)
        if config.get("eval_every") and step % int(config["eval_every"]) == 0:
            print(f"[xring2] checkpoint metaphor at step {step} (adapters live in memory; export happens at the end)", flush=True)

    if args.no_export:
        print("[xring2] done (--no-export)", flush=True)
        return 0
    merged = merge_lora(model)
    print(f"[xring2] merged {merged} LoRA layers; saving to {output_dir}", flush=True)
    model.config.use_cache = True
    model.save_pretrained(str(output_dir), safe_serialization=True)
    tokenizer.save_pretrained(str(output_dir))
    metadata = {
        "model_id": config["model_id"],
        "product_tier": config.get("product_tier"),
        "base_model": config.get("base_model_repo"),
        "base_model_path": config["base_model"],
        "base_mapping_note": config.get("base_mapping_note"),
        "dataset": config["dataset"],
        "tier": config.get("tier"),
        "samples_requested": len(rows),
        "train_examples": len(examples),
        "steps": steps,
        "batch_size": config.get("batch_size"),
        "grad_accum": config.get("grad_accum"),
        "max_length": config.get("max_length"),
        "lora_rank": config.get("rank"),
        "lora_alpha": config.get("alpha"),
        "lora_targets": len(targets),
        "trainable_parameters": trainable,
        "total_parameters": total,
        "learning_rate": config.get("lr"),
        "optimizer": "AdamW",
        "base_dtype": config.get("dtype"),
        "lora_dtype": "float32",
        "device": "cpu",
        "threads": config.get("threads"),
        "seed": seed,
        "training_seconds": round(time.time() - started, 1),
        "final_loss": record.get("loss"),
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "note": "CPU proof-of-concept run; not converged. See docs/xring2-plan.md for limitations.",
    }
    (output_dir / "xring2_training_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metadata, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

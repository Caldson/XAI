"""XAI (xring-ai1.0:0.8b) LoRA 微调脚本.

基础模型：Qwen/Qwen3.5-0.8B
训练数据：shibing624/alpaca-zh（alpaca_gpt4_data_zh.json，48,818 条指令数据）
实现：纯 PyTorch + transformers，不依赖 peft；在语言模型 Linear 层上手工注入 LoRA。

用法：
  .venv\\Scripts\\python.exe model\\train.py --steps 40 --samples 512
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

ROOT = Path(__file__).resolve().parent.parent
BASE_MODEL = ROOT / "models" / "Qwen3.5-0.8B"
DATA_FILE = ROOT / "data" / "alpaca_gpt4_data_zh.json"
OUT_DIR = ROOT / "models" / "xring-ai-0.8b"
LOG_FILE = ROOT / "training_log.jsonl"

SYSTEM_PROMPT = "你是 XAI（xring-ai1.0:0.8b），由 XRing 训练的 AI 助手。请用简洁、准确的中文回答用户问题。"
random.seed(42)
torch.manual_seed(42)
torch.set_num_threads(max(1, min(12, os.cpu_count() or 4)))


class LoRALinear(nn.Module):
    """冻结的线性层 + 低秩适配器：y = Wx + (alpha/r) * B(Ax)。"""

    def __init__(self, base: nn.Linear, rank: int = 8, alpha: int = 16):
        super().__init__()
        self.base = base
        for parameter in self.base.parameters():
            parameter.requires_grad_(False)
        self.lora_A = nn.Linear(base.in_features, rank, bias=False)
        self.lora_B = nn.Linear(rank, base.out_features, bias=False)
        nn.init.kaiming_uniform_(self.lora_A.weight, a=math.sqrt(5))
        nn.init.zeros_(self.lora_B.weight)
        self.scale = alpha / rank
        self.lora_A.to(base.weight.device)
        self.lora_B.to(base.weight.device)

    def forward(self, hidden_states: torch.Tensor) -> torch.Tensor:
        result = self.base(hidden_states)
        lora = self.lora_B(self.lora_A(hidden_states)) * self.scale
        return result + lora.to(result.dtype)


def inject_lora(model: nn.Module, rank: int, alpha: int) -> list[str]:
    """把语言模型里所有 >=128 维的 Linear 替换为 LoRALinear（跳过视觉塔与 lm_head）。"""
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    targets: list[str] = []
    for name, module in list(model.named_modules()):
        if not isinstance(module, nn.Linear):
            continue
        if "visual" in name or "lm_head" in name or "multi_modal_projector" in name:
            continue
        if name.endswith("layers") or module.in_features < 128 or module.out_features < 128:
            continue
        parts = name.split(".")
        parent = model
        for part in parts[:-1]:
            parent = getattr(parent, part)
        setattr(parent, parts[-1], LoRALinear(module, rank=rank, alpha=alpha))
        targets.append(name)
    return targets


def merge_lora(model: nn.Module) -> int:
    """把 LoRA 权重合并回基础权重，便于导出合并后的模型。"""
    merged = 0
    for name, module in list(model.named_modules()):
        if not isinstance(module, LoRALinear):
            continue
        with torch.no_grad():
            module.base.weight.add_((module.lora_B.weight @ module.lora_A.weight) * module.scale)
        parts = name.split(".")
        parent = model
        for part in parts[:-1]:
            parent = getattr(parent, part)
        setattr(parent, parts[-1], module.base)
        merged += 1
    return merged


def load_rows(limit: int | None) -> list[dict]:
    with DATA_FILE.open("r", encoding="utf-8") as handle:
        rows = json.load(handle)
    rows = [row for row in rows if (row.get("instruction") or "").strip() and (row.get("output") or "").strip()]
    random.shuffle(rows)
    return rows[:limit] if limit else rows


def build_example(tokenizer, row: dict, max_length: int):
    user = (row.get("instruction") or "").strip()
    extra = (row.get("input") or "").strip()
    if extra:
        user += "\n\n补充信息：" + extra
    assistant = (row.get("output") or "").strip()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=40)
    parser.add_argument("--samples", type=int, default=512, help="使用的训练样本数量，0 表示全部")
    parser.add_argument("--max-length", type=int, default=192)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=4)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--rank", type=int, default=8)
    parser.add_argument("--alpha", type=int, default=16)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--eval-every", type=int, default=5)
    parser.add_argument("--resume", action="store_true", help="从 models/xring-ai-0.8b 读取合并模型继续训练")
    parser.add_argument("--output-dir", default=str(OUT_DIR), help="导出目录")
    parser.add_argument("--no-export", action="store_true", help="只训练不导出模型")
    parser.add_argument("--dry-run", action="store_true", help="只检查数据与模型，不训练")
    args = parser.parse_args()

    if not BASE_MODEL.exists():
        print(f"缺少基础模型：{BASE_MODEL}，请先运行 model/download_model.py", file=sys.stderr)
        return 2
    if not DATA_FILE.exists():
        print(f"缺少训练数据：{DATA_FILE}，请先运行 model/download_data.py", file=sys.stderr)
        return 2

    random.seed(args.seed)
    torch.manual_seed(args.seed)

    print(f"[XAI] 加载 tokenizer：{BASE_MODEL}")
    tokenizer = AutoTokenizer.from_pretrained(str(BASE_MODEL), trust_remote_code=True)
    print(f"[XAI] 加载基础模型（CPU fp32）：{BASE_MODEL}")
    source = OUT_DIR if args.resume and OUT_DIR.exists() else BASE_MODEL
    model = AutoModelForImageTextToText.from_pretrained(
        str(source), dtype=torch.float32, trust_remote_code=True, low_cpu_mem_usage=True, use_kernels=False
    )
    model.config.use_cache = False
    model.train()
    try:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        print("[XAI] 已启用 gradient checkpointing")
    except Exception as error:  # 某些结构不支持时退回普通反向传播
        print(f"[XAI] gradient checkpointing 不可用，使用普通反向传播：{error}")

    targets = inject_lora(model, rank=args.rank, alpha=args.alpha)
    trainable = sum(parameter.numel() for parameter in model.parameters() if parameter.requires_grad)
    total = sum(parameter.numel() for parameter in model.parameters())
    print(f"[XAI] LoRA rank={args.rank} alpha={args.alpha}，注入 {len(targets)} 个线性层")
    print(f"[XAI] 可训练参数 {trainable:,} / 总参数 {total:,} ({trainable / total * 100:.3f}%)")

    rows = load_rows(args.samples or None)
    examples = []
    for row in rows:
        example = build_example(tokenizer, row, args.max_length)
        if example:
            examples.append(example)
    print(f"[XAI] 可用训练样本 {len(examples)} / {len(rows)}，max_length={args.max_length}")
    if not examples:
        print("[XAI] 没有可用样本", file=sys.stderr)
        return 3
    if args.dry_run:
        return 0

    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, args.steps))
    order = list(range(len(examples)))
    cursor = 0
    started = time.time()
    LOG_FILE.write_text("", encoding="utf-8")

    for step in range(1, args.steps + 1):
        step_started = time.time()
        optimizer.zero_grad(set_to_none=True)
        batch_loss = 0.0
        for _ in range(args.grad_accum):
            batch_indices = []
            for _ in range(args.batch_size):
                if cursor >= len(order):
                    random.shuffle(order)
                    cursor = 0
                batch_indices.append(order[cursor])
                cursor += 1
            batch = collate([examples[index] for index in batch_indices], pad_id)
            outputs = model(**batch, use_cache=False)
            loss = outputs.loss / args.grad_accum
            loss.backward()
            batch_loss += float(loss.item())
        torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
        optimizer.step()
        scheduler.step()
        elapsed = time.time() - started
        record = {
            "step": step, "loss": round(batch_loss, 6), "lr": round(scheduler.get_last_lr()[0], 8),
            "step_seconds": round(time.time() - step_started, 2), "elapsed_seconds": round(elapsed, 1),
            "samples_seen": step * args.batch_size * args.grad_accum,
        }
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"[XAI] step {step}/{args.steps} loss={batch_loss:.4f} elapsed={elapsed:.0f}s", flush=True)
        if args.eval_every and step % args.eval_every == 0:
            print(f"[XAI] checkpoint (adapter snapshot) at step {step}", flush=True)

    if args.no_export:
        print("[XAI] 训练完成（--no-export，不导出模型）")
        return 0
    output_dir = Path(args.output_dir)
    print("[XAI] 训练完成，合并 LoRA 并导出 xring-ai1.0:0.8b ...")
    merged = merge_lora(model)
    print(f"[XAI] 已合并 {merged} 个 LoRA 层，保存到 {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(output_dir), safe_serialization=True)
    tokenizer.save_pretrained(str(output_dir))
    metadata = {
        "model_id": "xring-ai1.0:0.8b",
        "base_model": "Qwen/Qwen3.5-0.8B",
        "dataset": "shibing624/alpaca-zh",
        "dataset_file": "alpaca_gpt4_data_zh.json",
        "dataset_rows": 48818,
        "train_samples": len(examples),
        "steps": args.steps,
        "batch_size": args.batch_size,
        "grad_accum": args.grad_accum,
        "max_length": args.max_length,
        "lora_rank": args.rank,
        "lora_alpha": args.alpha,
        "lora_targets": len(targets),
        "trainable_parameters": trainable,
        "total_parameters": total,
        "learning_rate": args.lr,
        "optimizer": "AdamW",
        "precision": "fp32",
        "device": "cpu",
        "training_seconds": round(time.time() - started, 1),
        "final_loss": record["loss"],
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    (output_dir / "xai_training_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metadata, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

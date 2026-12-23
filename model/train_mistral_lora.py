"""Train a Mistral-7B-Instruct-v0.2 LoRA adapter and export it for Cloudflare Workers AI.

Why Mistral? Cloudflare Workers AI's LoRA fine-tune feature currently supports
@cf/mistral/mistral-7b-instruct-v0.2-lora (plus a 32B coder model). Uploading the
Qwen3.5-0.8B LoRA is not supported by Workers AI, so cloud inference uses this
Cloudflare-hosted base model + our own adapter.

Dataset: shibing624/alpaca-zh (alpaca_gpt4_data_zh.json).
Output: models/xring-ai-mistral-lora/adapter_model.safetensors
        models/xring-ai-mistral-lora/adapter_config.json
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
from transformers import AutoModelForCausalLM, AutoTokenizer

ROOT = Path(__file__).resolve().parent.parent
BASE_MODEL = ROOT / "models" / "Mistral-7B-Instruct-v0.2"
DATA_FILE = ROOT / "data" / "alpaca_gpt4_data_zh.json"
OUT_DIR = ROOT / "models" / "xring-ai-mistral-lora"
LOG_FILE = ROOT / "mistral_training_log.jsonl"

# Mistral-7B-Instruct-v0.2 has no system role; system/identity is put in the user turn.
USER_PREFIX = "你是 XAI（xring-ai），由 XRing 训练的 AI 助手。请用简洁、准确的中文回答用户问题。\n\n"
CHAT_TEMPLATE = (
    "{{ bos_token }}"
    "{% for message in messages %}"
    "{% if message['role'] == 'user' %}{{ '[INST] ' + message['content'] + ' [/INST]' }}"
    "{% elif message['role'] == 'assistant' %}{{ message['content'] + eos_token }}"
    "{% endif %}"
    "{% endfor %}"
    "{% if add_generation_prompt %}{{ ' ' }}{% endif %}"
)
TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")

random.seed(42)
torch.manual_seed(42)
torch.set_num_threads(max(1, min(14, os.cpu_count() or 4)))


class LoRALinear(nn.Module):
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
        if not name.endswith(TARGETS):
            continue
        parts = name.split(".")
        parent = model
        for part in parts[:-1]:
            parent = getattr(parent, part)
        setattr(parent, parts[-1], LoRALinear(module, rank=rank, alpha=alpha))
        targets.append(name)
    return targets


def export_peft_adapter(model: nn.Module, target: Path, rank: int, alpha: int) -> None:
    from safetensors.torch import save_file

    tensors: dict[str, torch.Tensor] = {}
    modules = 0
    for name, module in model.named_modules():
        if not isinstance(module, LoRALinear):
            continue
        prefix = "base_model.model." + name
        tensors[prefix + ".lora_A.weight"] = module.lora_A.weight.detach().to(torch.bfloat16).contiguous().cpu()
        tensors[prefix + ".lora_B.weight"] = module.lora_B.weight.detach().to(torch.bfloat16).contiguous().cpu()
        modules += 1
    target.mkdir(parents=True, exist_ok=True)
    save_file(tensors, str(target / "adapter_model.safetensors"), metadata={"format": "pt"})
    config = {
        "alpha_pattern": {},
        "auto_mapping": None,
        "base_model_name_or_path": "mistralai/Mistral-7B-Instruct-v0.2",
        "bias": "none",
        "fan_in_fan_out": False,
        "inference_mode": True,
        "init_lora_weights": True,
        "layer_replication": None,
        "layers_pattern": None,
        "layers_to_transform": None,
        "loftq_config": {},
        "lora_alpha": alpha,
        "lora_dropout": 0.05,
        "megatron_config": None,
        "megatron_core": "megatron.core",
        "modules_to_save": None,
        "peft_type": "LORA",
        "r": rank,
        "rank_pattern": {},
        "revision": None,
        "target_modules": list(TARGETS),
        "task_type": "CAUSAL_LM",
        "use_dora": False,
        "use_rslora": False,
        "model_type": "mistral",
    }
    (target / "adapter_config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[xai-mistral] 已导出 {modules} 个 LoRA 模块到 {target}")


def load_rows(limit: int | None) -> list[dict]:
    with DATA_FILE.open("r", encoding="utf-8") as handle:
        rows = json.load(handle)
    rows = [row for row in rows if (row.get("instruction") or "").strip() and (row.get("output") or "").strip()]
    random.shuffle(rows)
    return rows[:limit] if limit else rows


def build_example(tokenizer, row: dict, max_length: int):
    user = USER_PREFIX + (row.get("instruction") or "").strip()
    extra = (row.get("input") or "").strip()
    if extra:
        user += "\n\n补充信息：" + extra
    assistant = (row.get("output") or "").strip()
    messages = [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
    full_text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=False)
    prompt_text = tokenizer.apply_chat_template(messages[:-1], tokenize=False, add_generation_prompt=True)
    full_ids = tokenizer(full_text, add_special_tokens=False)["input_ids"]
    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    if len(full_ids) > max_length:
        return None
    labels = [-100] * len(prompt_ids) + full_ids[len(prompt_ids):]
    if len(labels) != len(full_ids) or sum(1 for value in labels if value != -100) < 8:
        return None
    return {"input_ids": full_ids, "labels": labels}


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
    parser.add_argument("--steps", type=int, default=8)
    parser.add_argument("--samples", type=int, default=64)
    parser.add_argument("--max-length", type=int, default=128)
    parser.add_argument("--grad-accum", type=int, default=2)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--rank", type=int, default=8)
    parser.add_argument("--alpha", type=int, default=16)
    parser.add_argument("--dtype", choices=["bfloat16", "float32"], default="bfloat16")
    parser.add_argument("--output-dir", default=str(OUT_DIR))
    parser.add_argument("--no-export", action="store_true")
    parser.add_argument("--no-grad-checkpoint", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not (BASE_MODEL / "config.json").exists():
        print(f"缺少 Mistral 基础模型：{BASE_MODEL}", file=sys.stderr)
        return 2
    if not DATA_FILE.exists():
        print(f"缺少训练数据：{DATA_FILE}", file=sys.stderr)
        return 2
    dtype = torch.bfloat16 if args.dtype == "bfloat16" else torch.float32
    print(f"[xai-mistral] 加载 tokenizer / 模型（{args.dtype}）：{BASE_MODEL}", flush=True)
    tokenizer = AutoTokenizer.from_pretrained(str(BASE_MODEL), local_files_only=True)
    tokenizer.chat_template = CHAT_TEMPLATE
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    model = AutoModelForCausalLM.from_pretrained(
        str(BASE_MODEL), dtype=dtype, low_cpu_mem_usage=True, use_kernels=False, local_files_only=True
    )
    model.config.use_cache = False
    model.train()
    if not args.no_grad_checkpoint:
        try:
            model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
            print("[xai-mistral] 已启用 gradient checkpointing", flush=True)
        except Exception as error:
            print(f"[xai-mistral] gradient checkpointing 不可用：{error}", flush=True)

    targets = inject_lora(model, args.rank, args.alpha)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())
    print(f"[xai-mistral] 注入 {len(targets)} 个 LoRA 模块，可训练 {trainable:,} / 总 {total:,}", flush=True)

    rows = load_rows(args.samples or None)
    examples = []
    for row in rows:
        example = build_example(tokenizer, row, args.max_length)
        if example:
            examples.append(example)
    print(f"[xai-mistral] 可用样本 {len(examples)} / {len(rows)}，max_length={args.max_length}", flush=True)
    if not examples:
        return 3
    if args.dry_run:
        return 0

    pad_id = tokenizer.pad_token_id
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.01)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, args.steps))
    order = list(range(len(examples)))
    cursor = 0
    started = time.time()
    LOG_FILE.write_text("", encoding="utf-8")
    print("[xai-mistral] optimizer ready, start training loop", flush=True)
    final_loss = None
    for step in range(1, args.steps + 1):
        step_started = time.time()
        optimizer.zero_grad(set_to_none=True)
        batch_loss = 0.0
        for _ in range(args.grad_accum):
            if cursor >= len(order):
                random.shuffle(order)
                cursor = 0
            batch = collate([examples[order[cursor]]], pad_id)
            cursor += 1
            print(f"[xai-mistral] step {step} forward (len={int(batch['input_ids'].shape[1])}) ...", flush=True)
            outputs = model(**batch, use_cache=False)
            print(f"[xai-mistral] step {step} backward loss={float(outputs.loss.item()):.4f} ...", flush=True)
            loss = outputs.loss / args.grad_accum
            loss.backward()
            batch_loss += float(loss.item())
        torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.0)
        optimizer.step()
        scheduler.step()
        final_loss = batch_loss
        elapsed = time.time() - started
        record = {"step": step, "loss": round(batch_loss, 6), "lr": round(scheduler.get_last_lr()[0], 8), "step_seconds": round(time.time() - step_started, 2), "elapsed_seconds": round(elapsed, 1)}
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"[xai-mistral] step {step}/{args.steps} loss={batch_loss:.4f} elapsed={elapsed:.0f}s", flush=True)
        if final_loss is not None and final_loss < 0.05:
            print("[xai-mistral] loss 已很低，提前结束", flush=True)
            break

    metadata = {
        "model_id": "xring-ai1.0:0.8b",
        "cloud_base_model": "@cf/mistral/mistral-7b-instruct-v0.2-lora",
        "local_base_model": "mistralai/Mistral-7B-Instruct-v0.2",
        "dataset": "shibing624/alpaca-zh",
        "dataset_rows": 48818,
        "train_samples": len(examples),
        "steps": step,
        "max_length": args.max_length,
        "lora_rank": args.rank,
        "lora_alpha": args.alpha,
        "lora_targets": len(targets),
        "trainable_parameters": trainable,
        "total_parameters": total,
        "learning_rate": args.lr,
        "optimizer": "AdamW",
        "precision": args.dtype,
        "device": "cpu",
        "training_seconds": round(time.time() - started, 1),
        "final_loss": final_loss,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    if not args.no_export:
        export_peft_adapter(model, Path(args.output_dir), args.rank, args.alpha)
        (Path(args.output_dir) / "xai_adapter_metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metadata, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

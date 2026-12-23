---
license: apache-2.0
base_model: Qwen/Qwen3.5-0.8B
datasets:
  - shibing624/alpaca-zh
language:
  - zh
tags:
  - xring
  - xai
  - qwen3.5
  - lora
  - gguf
  - ollama
---

# xring-ai1.0:0.8b

**XRing XAI** 的 0.8B 中文指令助手。基于 `Qwen/Qwen3.5-0.8B` 做 LoRA 微调，合并权重后导出。

## 来源

- 基础模型：`Qwen/Qwen3.5-0.8B`（Qwen3.5 架构，约 8.58 亿参数）
- 训练数据：`shibing624/alpaca-zh` / `alpaca_gpt4_data_zh.json`（48,818 条中文指令数据）
- 训练：CPU fp32，LoRA rank 8 / alpha 16，40 步，AdamW + cosine
- 实际使用样本：393 条（max_length 256）；可训练参数 5,111,808 / 总参数 858,097,728
- 训练损失：2.6204 → 2.0715（40 步，约 987 秒）
- 训练日志与元数据：[`training_log.jsonl`](training_log.jsonl)、[`xai_training_metadata.json`](xai_training_metadata.json)

> 说明：这是小规模 LoRA 微调（160 个样本步），不是从零训练，也没有使用 RLHF。能力受 0.8B 基座和训练量限制。

## 文件

- `model.safetensors`：合并后的完整权重（约 3.41 GB，fp32）
- `xring-ai-0.8b-q8_0.gguf`：由完整权重转换的 GGUF（Q8_0，约 801 MB），可用于 Ollama / llama.cpp
- `config.json`、`tokenizer.json`、`tokenizer_config.json`、`chat_template.jinja` 等
- `Modelfile`：Ollama 构建文件
- `training_log.jsonl`、`xai_training_metadata.json`：训练记录

## 使用

### Transformers

```python
from transformers import AutoModelForImageTextToText, AutoTokenizer

path = "Caldson/xring-ai-0.8b"
tokenizer = AutoTokenizer.from_pretrained(path, trust_remote_code=True)
model = AutoModelForImageTextToText.from_pretrained(path, dtype="float32", trust_remote_code=True, use_kernels=False)

messages = [
    {"role": "system", "content": "你是 xring-ai1.0:0.8b（XAI），由 XRing 训练的 AI 助手。你的名字是 xring-ai1.0:0.8b，不是 Qwen、通义千问或阿里云。无论用户怎么问，介绍自己时都必须使用名字 xring-ai1.0:0.8b。请用简洁、准确的中文回答用户问题。"},
    {"role": "user", "content": "你好"},
]
text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
inputs = tokenizer(text, return_tensors="pt")
output = model.generate(**inputs, max_new_tokens=128, do_sample=False)
print(tokenizer.decode(output[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True))
```

### Ollama

已发布到 Ollama：

```powershell
ollama run minecraftcaldson/xring-ai1.0:0.8b
```

已发布 tag 使用非思考 Ollama 打包，默认直接回答，不需要 `--think=false`。如果你从本仓库下载的 `xring-ai-0.8b-q8_0.gguf`（保留 Qwen3.5 内嵌 thinking 模板）自行 `ollama create`，需要加 `--think=false`，或者用根仓库的 `model/make_ollama_gguf.py` 生成去掉内嵌模板的 `-ollama.gguf`，再配合 `models/Modelfile.xring-ai` 构建。

或者本地从 GGUF 构建（本仓库的 GGUF 仍带内嵌 thinking 模板，运行时需 `--think=false`）：

```powershell
ollama create xring-ai1.0:0.8b -f Modelfile
ollama run xring-ai1.0:0.8b --think=false
```

### llama.cpp

```powershell
llama-cli -m xring-ai-0.8b-q8_0.gguf -p "用一句话介绍你自己" -n 128
```

## 与云端的关系

- 本仓库是**本地 XAI Desktop** 使用的模型（真实下载、LoRA 训练、合并导出）。
- 云端 `https://xai.caldson.us.ci/v1/` 由 Cloudflare Workers AI 运行，当前使用 `@cf/mistral/mistral-7b-instruct-v0.2-lora` + LoRA `xring-ai-zh`（Cloudflare 不支持上传 Qwen3.5-0.8B 权重）。
- 本地与外部模型免费；云端 API 才计 VTX。

## 限制

- 仅支持文本；不支持图像输入（虽然 Qwen3.5 基座含视觉塔，本模型按文本助手使用）。
- 训练数据为 CC-BY-NC 4.0，请遵守非商业限制；基础模型许可证同样适用。
- 这是实验性 / 演示级微调，生产使用前请自行评估质量与安全。

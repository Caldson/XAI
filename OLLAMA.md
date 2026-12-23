# XAI on Ollama

已发布到 Ollama 官方 registry 的模型系列：

## XRing AI 2.0（Beta / PoC）— `xring-ai2.0:0.5b` / `xring-ai2.0:0.8b`

- 模型页：<https://ollama.com/minecraftcaldson/xring-ai2.0>
- 拉取：`ollama pull minecraftcaldson/xring-ai2.0:0.8b`（Vitual XRing 当前使用）；`ollama pull minecraftcaldson/xring-ai2.0:0.5b`
- 运行：`ollama run minecraftcaldson/xring-ai2.0:0.8b`。**不需要** `--think=false`；已使用非思考打包（见下），默认直接输出最终回答。
- 定位：**Beta / PoC，未收敛**。0.5b / 0.8b 都是 16 步 CPU LoRA（basic tier 180 条 / medium tier 130 条；final loss 1.2313 / 1.5037），回答质量不稳定（SQL、日语等样例可能出错），只宜作为预览。详见 `docs/xring2-plan.md`。
- 命名与基座：Qwen3.5 没有 0.5B / 1B。`xring-ai2.0:0.5b` 与 `:0.8b` 实际**同为 Qwen3.5-0.8B 基座**（752.39M 参数、Q8_0、811,833,408 字节的模型层）；两者权重不同（训练数据档位不同：basic vs medium），但不是不同尺寸的模型。`xring-ai2.0:1b` 映射到 Qwen3.5-2B，**尚未训练、未发布**（见下）。
- 已发布 tag：`minecraftcaldson/xring-ai2.0:0.5b`、`minecraftcaldson/xring-ai2.0:0.8b`（2026-12-23）。
- 发布前必须使用 Ollama 专用 GGUF：**不要**直接导入带 Qwen3.5 内嵌 thinking 模板的 `xring-ai2.0-*-q8_0.gguf`。旧做法会导致 `ollama show` 的 Capabilities 含 `thinking`，`/v1/chat/completions` 返回的 `content` 为空而 `reasoning_content` 有内容（`think:false` 在 OpenAI 端点也无效）。
- 修复方式（与 1.0 相同）：用 `model/make_ollama_gguf.py` 复制一份 GGUF 并移除 `tokenizer.chat_template`（不改权重、不改原 GGUF），Modelfile 里显式写带空 `<think></think>` 预填的 ChatML 模板，再 `ollama create`。
- 发布验证（2026-12-23，本机 Ollama 0.40.21）：
  - `ollama show xring-ai2.0:0.8b` / `:0.5b` → `template source go_template`，Capabilities 只有 `completion`（无 `thinking`）。
  - `ollama show minecraftcaldson/xring-ai2.0:0.8b` 同样只有 `completion`。
  - `/api/chat` 与 `/v1/chat/completions` 都返回非空 `content`，`message.thinking` / `reasoning_content` 为空。0.8b 示例：`我是 XRing AI 2.0 (xring-ai2.0:0.8b)，由 XRing 基于 Qwen3.5-0.8B 微调的编程教学助手。`
  - `ollama run minecraftcaldson/xring-ai2.0:0.8b --nowordwrap "用一句话介绍你自己。"` 直接输出最终回答（无 `Thinking Process`）。
  - 删除本地 `minecraftcaldson/*` tag 后重新 `ollama pull` 两个 tag 均成功；registry manifest 的 model 层 digest 与本地一致（0.8b `sha256:f3e8460a…`、0.5b `sha256:c34259f4…`，各 811,833,408 字节）。registry 规范化 manifest 的 digest 与本地 tag ID 不同（registry 侧带 `from` 等字段），但权重 / 模板 / 系统提示层一致。

### XRing AI 2.0 本机打包 / 发布流程（可复现）

```powershell
cd C:\Users\minec\Desktop\项目\GitHub\XAI

# 1) 生成 Ollama 专用 GGUF（移除内嵌 chat_template；不改原文件）
.venv\Scripts\python.exe model\make_ollama_gguf.py `
  --input models/xring2/xring-ai2.0-0.8b-q8_0.gguf `
  --output models/xring2/xring-ai2.0-0.8b-q8_0-ollama.gguf
.venv\Scripts\python.exe model\make_ollama_gguf.py `
  --input models/xring2/xring-ai2.0-0.5b-q8_0.gguf `
  --output models/xring2/xring-ai2.0-0.5b-q8_0-ollama.gguf

# 2) 创建本地 tag（Modelfile 中 FROM 为 ../../models/xring2/*-ollama.gguf，需在 model\xring2 下执行）
cd model\xring2
ollama create xring-ai2.0:0.8b -f Modelfile.xring-ai2.0-0.8b
ollama create xring-ai2.0:0.5b -f Modelfile.xring-ai2.0-0.5b

# 3) 发布（用户已授权）
ollama cp xring-ai2.0:0.8b minecraftcaldson/xring-ai2.0:0.8b
ollama push minecraftcaldson/xring-ai2.0:0.8b
ollama cp xring-ai2.0:0.5b minecraftcaldson/xring-ai2.0:0.5b
ollama push minecraftcaldson/xring-ai2.0:0.5b
cd ..\..
```

Modelfile 的系统提示（0.8b / 0.5b 仅 ID 不同）：
`你是 XRing AI 2.0（ID：xring-ai2.0:0.8b），由 XRing 基于 Qwen3.5-0.8B 微调的编程教学助手。介绍自己时必须使用名字 XRing AI 2.0（xring-ai2.0:0.8b），不要自称 Qwen、通义千问或 XingAI；被问到基础模型时，如实回答基础模型是 Qwen3.5-0.8B。请用用户使用的语言（中文/English/日本語）回答，先给思路再给可运行代码；不确定时如实说明。`

本机打包文件：
- `model/xring2/Modelfile.xring-ai2.0-0.5b`、`model/xring2/Modelfile.xring-ai2.0-0.8b`
- `models/xring2/xring-ai2.0-0.5b-q8_0-ollama.gguf`、`models/xring2/xring-ai2.0-0.8b-q8_0-ollama.gguf`（各 811,833,408 字节）

### `xring-ai2.0:1b`（未发布，无权重）

- 目前**没有** `xring-ai2.0:1b` 的权重、GGUF、Ollama 本地 tag 或 registry tag；仓库只有 `model/xring2/configs/1b.json`（基座映射 `models/Qwen3.5-2B`，数据 `xring2-most.jsonl`，24 steps / 1024 samples / max_length 320 / bf16）。`models/Qwen3.5-2B` 也不在本机。
- 不要用 0.8b 权重冒充 1b；Qwen3.5 没有 1B，`1b` 的真实基座是 2B。
- 如需训练/发布 1b（需 Lead 确认）：
  1. 下载 `Qwen/Qwen3.5-2B` 到 `models/Qwen3.5-2B`（约 4 GB bf16）。
  2. `.venv\Scripts\python.exe model\xring2\train_xring2.py --profile 1b`。估计需要 **≥8–12 GB 空闲内存**（2B bf16 权重约 4 GB + 激活/梯度；fp32 则 ~8 GB 权重，不建议）；本机空闲约 8.6 GB 时仍偏紧，建议先停掉占用内存的进程，或降低 `--samples` / `--steps` / `--max-length`。CPU 上 24 步预计 25–40+ 分钟（视并发负载；0.8B 16 步/130 样本实测 6.6 分钟）。
  3. 导出 GGUF → `make_ollama_gguf.py` 生成 `-ollama.gguf` → 新增 `Modelfile.xring-ai2.0-1b`（`FROM` 指向该文件、ID 改 `xring-ai2.0:1b`）→ `ollama create xring-ai2.0:1b -f ...` → `ollama cp` + `ollama push minecraftcaldson/xring-ai2.0:1b`。
  4. 训练后按同样方法检查 `ollama show` 只剩 `completion`、`/v1/chat/completions` 的 `content` 非空。

## XRing AI 1.0 — `xring-ai1.0:0.8b`

- 模型页：<https://ollama.com/minecraftcaldson/xring-ai1.0>
- 拉取：`ollama pull minecraftcaldson/xring-ai1.0:0.8b`
- 运行：`ollama run minecraftcaldson/xring-ai1.0:0.8b`
- 直接运行即可，**不需要**再加 `--think=false`。该 tag 使用“非思考”Ollama 打包（见下方），`Thinking...` 不会再无限循环，输出是最终回答。

### XRing AI 1.0 本机导出/发布流程

1. 用 llama.cpp 把合并后的 safetensors 转成 GGUF：

```powershell
git clone --depth 1 https://github.com/ggml-org/llama.cpp.git
$env:PYTHONPATH = ".\llama.cpp\gguf-py"
.venv\Scripts\python.exe .\llama.cpp\convert_hf_to_gguf.py `
  .\models\xring-ai-0.8b `
  --outfile .\models\xring-ai-0.8b-q8_0.gguf `
  --outtype q8_0
```

2. 生成 Ollama 专用 GGUF（去掉 Qwen3.5 内嵌的 thinking chat template）：

```powershell
.venv\Scripts\python.exe .\model\make_ollama_gguf.py
# 产物：models\xring-ai-0.8b-q8_0-ollama.gguf
```

3. 用 Modelfile 创建 Ollama 模型：

```powershell
cd models
ollama create xring-ai1.0:0.8b -f .\Modelfile.xring-ai
```

4. 推送到自己的 Ollama 命名空间：

```powershell
ollama signin
ollama cp xring-ai1.0:0.8b minecraftcaldson/xring-ai1.0:0.8b
ollama push minecraftcaldson/xring-ai1.0:0.8b
```

## 注意：thinking 输出

Qwen3.5 原始 GGUF 的内嵌 chat template 声明了 thinking 能力；Ollama 会优先使用这个内嵌模板，因此直接 `ollama run` 默认会进入很长的思考，甚至把 512 token 预算全部耗在思考上而不回答。本仓库从两个层面处理：

1. 发布的 `minecraftcaldson/xring-ai1.0:0.8b` 和 `minecraftcaldson/xring-ai2.0:{0.5b,0.8b}` 都使用 **`*-ollama.gguf`**（已移除内嵌 chat template，`ollama show` 的 Capabilities 只有 `completion`），并在 `Modelfile` 里显式写入带空 `<think></think>` 预填的 ChatML 模板，因此默认直接输出回答。
2. 如果你手动从 HF 的 `xring-ai-0.8b-q8_0.gguf`（仍带内嵌 thinking 模板）重建，需要显式关闭思考：

```powershell
ollama run minecraftcaldson/xring-ai1.0:0.8b --think=false "你好"
```

API 调用（旧版 GGUF）可以传 `"think": false`；新版发布 tag 不需要。

```json
{
  "model": "minecraftcaldson/xring-ai1.0:0.8b",
  "messages": [{"role": "user", "content": "你好"}],
  "stream": false
}
```

本地 XAI server 的本地引擎默认 `enable_thinking=false`；Ollama provider 会按请求里的 `think` 参数调用 `/api/chat`，不受 Ollama CLI 默认 thinking 影响。

## 注意：偶发重复 / 抽风

0.8B 小模型在长回答或联网失败时可能重复同一句话。当前 Modelfile 已加入 `repeat_penalty 1.15`、`repeat_last_n 256`、`top_k 40`、`num_predict 512`，并收紧系统提示。XAI Desktop / 本地服务还会在返回前截断重复段落。XRing AI 2.0 的两个 PoC 模型同样有这一风险，且未收敛，回答错误率更高。

Ollama 桌面端自带「联网搜索」需要 Ollama Cloud 订阅，免费账号搜索时会返回：

```text
Error: search API error (status 402)
```

这不是 `xring-ai1.0:0.8b` 的报错。可以在 Ollama 桌面端关闭联网搜索，或改用 XAI Desktop 自带的 `web-search` 工具（本地服务直接抓取 Bing/百度，不依赖 Ollama Cloud）。

## 文件

- `models/xring-ai-0.8b-q8_0.gguf`：Q8_0 GGUF（约 801 MB，保留 Qwen3.5 内嵌模板，供 llama.cpp server 使用）
- `models/xring-ai-0.8b-q8_0-ollama.gguf`：Ollama 专用 GGUF（同样权重，移除内嵌 chat template；由 `model/make_ollama_gguf.py` 生成）
- `models/Modelfile.xring-ai`：Ollama Modelfile（FROM 指向 `-ollama.gguf`，显式非思考模板）
- 本地模型：`xring-ai1.0:0.8b`（Ollama 列表可见；与已发布的 `minecraftcaldson/xring-ai1.0:0.8b` 同为修复后的非思考打包）
- `models/xring2/xring-ai2.0-0.5b-q8_0-ollama.gguf`、`models/xring2/xring-ai2.0-0.8b-q8_0-ollama.gguf`：2.0 的 Ollama 专用 GGUF（移除内嵌 chat template，811,833,408 B）
- `model/xring2/Modelfile.xring-ai2.0-0.5b`、`model/xring2/Modelfile.xring-ai2.0-0.8b`：2.0 Modelfile（FROM 指向对应 `-ollama.gguf`，显式非思考模板）
- 本地模型：`xring-ai2.0:0.5b`、`xring-ai2.0:0.8b`（与已发布 `minecraftcaldson/xring-ai2.0:*` 权重层相同）
- **不存在**：`xring-ai2.0:1b`、`xring-ai-coder1.0` 的权重 / Ollama tag / registry tag

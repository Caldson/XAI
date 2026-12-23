# XAI on Ollama

已发布到 Ollama 官方 registry：

- 模型页：<https://ollama.com/minecraftcaldson/xring-ai1.0>
- 拉取：`ollama pull minecraftcaldson/xring-ai1.0:0.8b`
- 运行：`ollama run minecraftcaldson/xring-ai1.0:0.8b`
- 直接运行即可，**不需要**再加 `--think=false`。该 tag 使用“非思考”Ollama 打包（见下方），`Thinking...` 不会再无限循环，输出是最终回答。

## 本机导出/发布流程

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

1. 发布用的 `minecraftcaldson/xring-ai1.0:0.8b` 使用 **`xring-ai-0.8b-q8_0-ollama.gguf`**（已移除内嵌 chat template，`ollama show` 的 Capabilities 只有 `completion`），并在 `Modelfile` 里显式写入带空 `<think></think>` 预填的 ChatML 模板，因此默认直接输出回答。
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

0.8B 小模型在长回答或联网失败时可能重复同一句话。当前 Modelfile 已加入 `repeat_penalty 1.15`、`repeat_last_n 256`、`top_k 40`、`num_predict 512`，并收紧系统提示。XAI Desktop / 本地服务还会在返回前截断重复段落。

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

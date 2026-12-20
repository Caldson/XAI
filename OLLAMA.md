# XAI on Ollama

已发布到 Ollama 官方 registry：

- 模型页：<https://ollama.com/minecraftcaldson/xring-ai>
- 拉取：`ollama pull minecraftcaldson/xring-ai:0.8b`
- 运行：`ollama run minecraftcaldson/xring-ai:0.8b`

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

2. 用 Modelfile 创建 Ollama 模型：

```powershell
cd models
ollama create xring-ai:0.8b -f .\Modelfile.xring-ai
```

3. 推送到自己的 Ollama 命名空间：

```powershell
ollama signin
ollama cp xring-ai:0.8b minecraftcaldson/xring-ai:0.8b
ollama push minecraftcaldson/xring-ai:0.8b
```

## 注意：thinking 输出

Qwen3.5 GGUF 默认会先输出 `<think>` 推理。建议：

```powershell
ollama run minecraftcaldson/xring-ai:0.8b --think=false "你好"
```

API 调用：

```json
{
  "model": "minecraftcaldson/xring-ai:0.8b",
  "messages": [{"role": "user", "content": "你好"}],
  "stream": false,
  "think": false
}
```

如果不关闭 thinking，Ollama 的 `/api/chat` 会把推理放在 `message.thinking`、正文放在 `message.content`。本仓库的 GGUF 使用 Qwen3.5 chat 模板和 `<|im_end|>` stop token。

## 文件

- `models/xring-ai-0.8b-q8_0.gguf`：Q8_0 GGUF（约 801 MB）
- `models/Modelfile.xring-ai`：Ollama Modelfile
- 本地模型：`xring-ai:0.8b`（Ollama 列表可见）

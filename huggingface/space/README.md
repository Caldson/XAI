---
title: xring-ai 0.8b Chat
emoji: 🤖
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 8080
pinned: false
license: apache-2.0
short_description: OpenAI-compatible llama.cpp server for xring-ai1.0:0.8b
---

# xring-ai1.0:0.8b — llama.cpp Space

这个 Space 用 [llama.cpp](https://github.com/ggml-org/llama.cpp) 的官方 CPU server 镜像运行 **xring-ai1.0:0.8b**
（`Qwen/Qwen3.5-0.8B` + LoRA 合并权重，Q8_0 GGUF，约 812 MB），对外提供 OpenAI 兼容接口：

- 模型仓库：<https://huggingface.co/Caldson/xring-ai-0.8b>
- 权重文件：`xring-ai-0.8b-q8_0.gguf`（构建镜像时从上面的仓库下载）
- Ollama 版本：`ollama pull minecraftcaldson/xring-ai1.0:0.8b`

## 接口

Base URL：`https://<owner>-<space>.hf.space/v1`（本 Space 为 `https://caldson-xring-ai-chat.hf.space/v1`）

```bash
curl https://caldson-xring-ai-chat.hf.space/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{
    "model": "xring-ai1.0:0.8b",
    "messages": [{"role": "user", "content": "你是什么模型？"}],
    "max_tokens": 128,
    "stream": false
  }'
```

- `GET /health`：存活探针（llama.cpp 自带）
- `GET /v1/models`：返回模型别名 `xring-ai1.0:0.8b`
- 浏览器打开根路径可以直接使用 llama.cpp 自带的 Web UI。

## 行为说明

- **thinking 默认关闭**：GGUF 内嵌的 Qwen3.5 chat template 在未传入 `enable_thinking=true` 时
  会预填空的 `<think>\n\n</think>\n\n`，与 Ollama `Modelfile` 的做法一致；启动参数另外显式传了
  `--reasoning off --reasoning-budget 0`，避免模型把推理过程混进正文。
- 上下文长度 4096（`-c 4096`），由 `XAI_CTX_SIZE` 覆盖。
- 模型别名固定为 `xring-ai1.0:0.8b`；llama.cpp 不校验请求里的 `model` 字段，但建议客户端照传。
- 支持 `tools` / `tool_choice`（`--jinja` + 模板内置的 tool call 语法），可用于 Worker 的 web 工具循环。

## 环境变量（可选）

在 Space 的 Settings → Variables and secrets 里配置：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `XAI_API_KEY` | 空 | 设置后 llama-server 启用 `--api-key`，调用方需带 `Authorization: Bearer <key>` |
| `XAI_MODEL_PATH` | `/models/xring-ai-0.8b-q8_0.gguf` | 模型文件路径 |
| `XAI_MODEL_URL` | HF 仓库直链 | 启动时发现模型缺失才会下载 |
| `XAI_MODEL_ALIAS` | `xring-ai1.0:0.8b` | OpenAI 响应里的模型名 |
| `XAI_CTX_SIZE` | `4096` | 上下文长度 |
| `XAI_PARALLEL` | `1` | 并发槽位数（每槽位共享上下文预算） |
| `XAI_THREADS` | `nproc` | CPU 线程数 |
| `PORT` | `8080` | 监听端口，需与 README 的 `app_port` 一致 |

## 硬件与限制

- 默认使用 **免费 CPU Basic**（2 vCPU / 16 GB RAM）：Q8_0 0.8B 约 0.8 GB 权重，4096 上下文可以轻松放下，
  但生成速度有限（通常个位数到十几 token/s），且只适合低并发。
- 免费 Space 在 48 小时无访问后会 **休眠**，下一次请求需要重新拉起容器（冷启动通常几十秒；
  如果模型在镜像里，无需重新下载）。Worker 侧的 fetch 若超时，会在下一轮请求恢复。
- 公共 Space 意味着任何知道 URL 的人都能调用；如需限制，设置 `XAI_API_KEY`，并在 Worker 侧用
  `wrangler secret put UPSTREAM_API_KEY` 配置同一个值。
- 构建镜像时会把 812 MB 的 GGUF 打进镜像，首次构建需要几分钟。

## 部署

见仓库里的 `huggingface/space/deploy.py`（本文件不会上传到 Space）：

```powershell
$env:HF_HOME = "<repo>\.hf_home"
$env:HF_ENDPOINT = "https://hf-mirror.com"   # 本机直连 huggingface.co 不通时
.venv\Scripts\python.exe huggingface\space\deploy.py
```

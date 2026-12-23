# XAI on Cloudflare

## 结论

`https://xai.caldson.us.ci/v1/` 现在**默认使用真实的 XRing AI 2.0（Beta）**（`xring-ai2.0:0.5b`，同时提供 `xring-ai2.0:0.8b` 与 legacy `xring-ai1.0:0.8b`）：

- 推理位置：本机三个 `llama.cpp` server 实例（1.0 / 2.0 0.8b / 2.0 0.5b），经带鉴权的路由器 + 公网隧道暴露给 Cloudflare Worker
- Worker：`worker/index.js` 负责模型目录/路由、OpenAI / Anthropic 协议、VTX 认证与计费、内置 web 工具循环
- 上游地址与 API Key 保存在 Worker secrets：`UPSTREAM_BASE_URL`、`UPSTREAM_API_KEY`
- 上游不可达：`xring-ai2.0:*` 返回 502（不会用 Workers AI 冒充 2.0）；legacy `xring-ai1.0:0.8b` 自动回退到 Workers AI，响应里的 `xai_backend` 会显示 `"upstream"` 或 `"workers-ai"`；`GET /health` 显示配置的模型目录
- `xring-ai2.0:1b` 没有权重、尚未训练/发布；请求该 ID 返回 `model_not_available`
- API 模型 ID 以 `GET /v1/models` 为准：`xring-ai2.0:0.5b` / `xring-ai2.0:0.8b` / `xring-ai1.0:0.8b`；`xring-ai2.0` 作为别名指向默认 0.5b

一键启动/停止本机桥接见 [cloud-model/README.md](cloud-model/README.md)。当前隧道是临时第三方地址
（Worker secret 里，不进 Git）；加一条 DNS CNAME 后可切换到稳定的 Cloudflare Named Tunnel。
**只要还走本机 llama.cpp，本机就必须开机。**

## 降级：Workers AI（Cloudflare 自己运行）

当 `UPSTREAM_BASE_URL` 未配置或上游失败时，Worker 使用 Cloudflare Workers AI：

- 推理模型：`@cf/mistral/mistral-7b-instruct-v0.2-lora`
- LoRA 适配器：`xring-ai-zh`（Cloudflare 账户内的 fine-tune）
- 推理执行位置：Cloudflare Workers AI GPU 网络（Worker 只负责认证、计费、上下文和工具）
- 响应里的 `xai_backend` 为 `"workers-ai"`，这不是本地训练的 Qwen3.5-0.8B

### 为什么不能把 0.8B 权重直接放 Workers AI

Cloudflare Workers AI 目前**不支持上传任意完整权重**。它只提供 LoRA 方式：

- 仅支持白名单基座（当前账户可见：`@cf/mistral/mistral-7b-instruct-v0.2-lora`、`@cf/qwen/qwen2.5-coder-32b-instruct`）
- 适配器必须 rank ≤ 8（或 ≤ 32 的特定场景）
- 适配器文件 < 300MB，文件名必须为 `adapter_model.safetensors` + `adapter_config.json`
- 不接受 Qwen3.5-0.8B 架构的 LoRA

所以本地 XAI Desktop 继续使用我们真实下载并微调的 `Qwen3.5-0.8B`（`models/xring-ai-0.8b`）；
云端优先通过本机 llama.cpp 隧道提供同一个模型，失败时降级到 `Mistral-7B-Instruct-v0.2 + xring-ai-zh LoRA`。

`xring-ai-zh` 来自公开的中文指令 LoRA 适配器（`svjack/DPO_Bactrian_X_ZH_RJ_EN_ORPO_Mistral7B_v2_inst_lora_small`，基座 `mistralai/Mistral-7B-Instruct-v0.2`），已按 Cloudflare 要求补上 `"model_type": "mistral"` 后上传。它**不是**用本次 `alpaca-zh` 训练出的 Qwen 适配器，特此说明。

## 真正的云端托管（不依赖本机）

当前账号的可行选项：

- **Hugging Face Docker Space**：文件与部署脚本已就绪（`huggingface/space/`），但免费 `cpu-basic`
  托管 Docker Space 需要 HF **PRO**（当前账号非 PRO，创建返回 402）；开 PRO 后
  `python huggingface\space\deploy.py` 一条命令即可上线，不再依赖本机。
- **Cloudflare Containers**：需要 Workers Paid；当前 free 计划不可用。
- **VPS**：最稳的付费自托管方案，尚未配置。

详细调研与命令见 [docs/cloud-model-plan.md](docs/cloud-model-plan.md)。

## Cloudflare 账户内的 fine-tune

```text
name:  xring-ai-zh
id:    4ef9b938-a029-4c5f-a4c6-b2f24a441457
model: @cf/mistral/mistral-7b-instruct-v0.2-lora
```

查看：

```powershell
cd worker
npx wrangler ai finetune list
```

上传/重建（需要 Cloudflare 登录，具备 Workers AI 写权限）：

```powershell
npx wrangler ai finetune create "@cf/mistral/mistral-7b-instruct-v0.2-lora" xring-ai-zh "..\models\cloudflare-lora-zh"
```

## Worker 配置

`worker/wrangler.toml`：

```toml
[vars]
WORKERS_AI_MODEL = "@cf/mistral/mistral-7b-instruct-v0.2-lora"
WORKERS_AI_LORA = "xring-ai-zh"
```

`worker/index.js` 中通过：

```js
const aiInput = { messages, max_tokens, temperature };
if (env.WORKERS_AI_LORA) aiInput.lora = env.WORKERS_AI_LORA;
const result = await env.AI.run(aiModel, aiInput);
```

Cloudflare 在自己网络内完成模型推理，Worker 返回 OpenAI / Anthropic 格式，并照常走 VTX 计费。

## 本地复现

```powershell
cd worker
npx wrangler deploy
```

部署后用 VTX Token 或 API Key 调用：

```powershell
curl https://xai.caldson.us.ci/v1/chat/completions `
  -H "Authorization: Bearer <VTX_TOKEN>" `
  -H "Content-Type: application/json" `
  -d '{"model":"xring-ai1.0:0.8b","messages":[{"role":"user","content":"你是谁？"}],"max_tokens":128}'
```

## 备注

- Workers AI 的 LoRA 能力目前是 open beta；Cloudflare 可能调整支持范围。
- 云端账号内另外保留了早期测试用的 fine-tune（`xring-ai`、`xring-ai-mistral`）；当前 `WORKERS_AI_LORA` 指向 `xring-ai-zh`。
- 本地训练脚本 `model/train_mistral_lora.py` 保留用于将来在足够显存/内存的机器上训练自己的 Mistral LoRA；当前 32GB CPU 环境未能完成 7B 反向传播，所以云端没有使用它。

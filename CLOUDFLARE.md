# XAI on Cloudflare

## 结论

云端推理已经迁到 Cloudflare Workers AI 自己运行：

- 推理模型：`@cf/mistral/mistral-7b-instruct-v0.2-lora`
- LoRA 适配器：`xring-ai-zh`（Cloudflare 账户内的 fine-tune）
- 推理执行位置：Cloudflare Workers AI GPU 网络（Worker 只负责认证、计费、上下文和工具）
- API 模型 ID 仍保持为 `xring-ai:0.8b`（客户端兼容）

## 为什么不是直接上传 0.8B 权重

Cloudflare Workers AI 目前**不支持上传任意完整权重**。它只提供 LoRA 方式：

- 仅支持白名单基座（当前账户可见：`@cf/mistral/mistral-7b-instruct-v0.2-lora`、`@cf/qwen/qwen2.5-coder-32b-instruct`）
- 适配器必须 rank ≤ 8（或 ≤ 32 的特定场景）
- 适配器文件 < 300MB，文件名必须为 `adapter_model.safetensors` + `adapter_config.json`
- 不接受 Qwen3.5-0.8B 架构的 LoRA

所以本地 XAI Desktop 继续使用我们真实下载并微调的 `Qwen3.5-0.8B`（`models/xring-ai-0.8b`）；云端改用 Cloudflare 实际托管的 `Mistral-7B-Instruct-v0.2 + xring-ai-zh LoRA`。

`xring-ai-zh` 来自公开的中文指令 LoRA 适配器（`svjack/DPO_Bactrian_X_ZH_RJ_EN_ORPO_Mistral7B_v2_inst_lora_small`，基座 `mistralai/Mistral-7B-Instruct-v0.2`），已按 Cloudflare 要求补上 `"model_type": "mistral"` 后上传。它**不是**用本次 `alpaca-zh` 训练出的 Qwen 适配器，特此说明。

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
  -d '{"model":"xring-ai:0.8b","messages":[{"role":"user","content":"你是谁？"}],"max_tokens":128}'
```

## 备注

- Workers AI 的 LoRA 能力目前是 open beta；Cloudflare 可能调整支持范围。
- 云端账号内另外保留了早期测试用的 fine-tune（`xring-ai`、`xring-ai-mistral`）；当前 `WORKERS_AI_LORA` 指向 `xring-ai-zh`。
- 本地训练脚本 `model/train_mistral_lora.py` 保留用于将来在足够显存/内存的机器上训练自己的 Mistral LoRA；当前 32GB CPU 环境未能完成 7B 反向传播，所以云端没有使用它。

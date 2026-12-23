# 在 DeepSeek Harness (DSH) 中使用 XRing AI 1.0

DSH 的 Web profile（`%USERPROFILE%\.dsh\profiles\web\cordis.patch.yml`）已添加独立的 **XRing AI** 模型栏：

- Provider id：`xring-ai`
- 显示名：`XRing AI`
- 模型：`xring-ai1.0:0.8b`，显示名 `XRing AI 1.0 [Beta]`
- 接口：`http://127.0.0.1:4350/v1`（XAI 本地 OpenAI 兼容 API，内部使用 `llama.cpp` 的 `--reasoning off`，因此不会像 Ollama 的 OpenAI 接口那样返回空 content）
- 默认模型：已设为 `xring-ai` / `xring-ai1.0:0.8b`

配置片段：

```yaml
- id: llm-pi-ai
  config:
    providers:
      xring-ai:
        displayName: XRing AI
        apiKeyEnv: OLLAMA_API_KEY
        api: openai-completions
        baseURL: http://127.0.0.1:4350/v1
        models:
          - id: "xring-ai1.0:0.8b"
            name: "XRing AI 1.0 [Beta]"
            contextWindow: 4096
            maxTokens: 512
            reasoningEfforts: false
            input:
              - text
- id: agent-default-model
  name: "@deepseek-ai/dsh-agent-default-model"
  config:
    provider: xring-ai
    model: xring-ai1.0:0.8b
```

`apiKeyEnv: OLLAMA_API_KEY` 只用于满足 DSH/pi-ai 对 OpenAI 兼容路由的非空鉴权要求；XAI 本地 API 不校验该值。DSH 已保存该凭据，无需额外填写。

使用前请确保 XAI 本地服务正在运行：

```powershell
cd C:\Users\minec\Desktop\项目\GitHub\XAI
.venv\Scripts\python.exe server\app.py --port 4350
```

Ollama 的 `xring-ai1.0:0.8b` 仍然可用（修复后的 tag 可直接 `ollama run xring-ai1.0:0.8b`，不再需要 `--think=false`），但 Ollama 的 OpenAI 兼容接口会把推理放进 `reasoning` 字段；DSH 这里使用带 `--reasoning off` 的本地 API，输出更干净。

说明：DSH 的本地工具（文件/命令）由 DSH 自己的 agent 负责；`xring-ai` 路由当前面向对话，小模型对复杂工具链的支持有限。模型切换后请按 DSH 的模型选择器选择 **XRing AI → XRing AI 1.0 [Beta]**。

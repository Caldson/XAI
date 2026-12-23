# XAI API 文档

- AI ID：`xring-ai1.0:0.8b`
- 云端 Base URL：`https://xai.caldson.us.ci/v1/`
- 本地 Base URL：`http://127.0.0.1:4350/v1/`（备用端口：4372、5050、8080）
- API 文档：`https://xai.caldson.us.ci/api-docs/`
- 协议：OpenAI Chat Completions、Anthropic Messages
- 云端推理：优先使用真实的 `xring-ai1.0:0.8b`（本机 llama.cpp server + 隧道），Worker 负责认证、计费、工具与协议转换；上游不可达时自动回退到 Cloudflare Workers AI（`@cf/mistral/mistral-7b-instruct-v0.2-lora` + LoRA `xring-ai-zh`）。响应中的 `xai_backend`（`upstream` / `workers-ai`）和 `GET /health` 会标明实际后端。本地推理：本仓库微调的 `Qwen3.5-0.8B`。API 模型 ID 统一为 `xring-ai1.0:0.8b`。

## 认证

云端 API 使用 VTX 登录 Token，或使用在 XAI 控制台 / Vitual XRing 创建的 API Key：

```http
Authorization: Bearer <VTX_TOKEN 或 xai_... API Key>
```

也可以使用 `x-api-key: <VTX_TOKEN 或 xai_... API Key>`。本地 API 不需要认证。

API Key 创建后只完整显示一次，请不要提交到公开仓库；可在 <https://xai.caldson.us.ci/index.html> 创建、查看和删除，删除后立即失效且无法恢复。API Key 与 VTX 账户绑定，调用从该账户余额扣费，且不享受 AI 聊天限免。

## 控制台与用量/预算

- XAI 控制台：`https://xai.caldson.us.ci/index.html`
- Vitual XRing 的 XAI 入口（`xai.html`）会直接跳转到该控制台。

控制台使用 VTX 登录，支持：

- API 消费趋势图：24 小时 / 1 周 / 1 月（默认）/ 1 年 / 自定义；仅统计付费 API 调用，AI 聊天限免记录不计入
- Token 消耗、所选范围总消费、今日已消费、所有总消费、当前 VTX 余额
- 创建 / 删除 API Key
- 设置每日 / 每周 / 每月预算（0 表示不限制）
- 查看 API 文档

用量接口（需要 VTX Token 或 API Key）：

```http
GET /api/me/usage?range=30d&from=<ms>&to=<ms>
```

`range` 支持 `24h`、`7d`、`30d`、`1y`、`custom`。返回 `summary`（`total_cost`、`today_cost`、`all_time_cost`、`total_tokens` 等）、`records`、`budget`、`balance`、`username`。`records` 只包含付费 API 调用（`cost_cents > 0`）；AI 聊天限免调用不计入消费记录。

预算接口：

```http
GET  /api/me/budget
POST /api/me/budget    {"daily": 5, "weekly": 20, "monthly": 50}
```

预算触发后云端请求返回 `402`，错误类型 `budget_exceeded`。云端模型会自动获得当前余额、今日/30 天/累计消费与预算上下文，因此可以直接回答“我余额多少 / 预算用了多少”。

## 模型列表

```http
GET /v1/models
```

```json
{"object":"list","data":[{"id":"xring-ai1.0:0.8b","object":"model","owned_by":"xring"}]}
```

## OpenAI Chat Completions

```http
POST https://xai.caldson.us.ci/v1/chat/completions
Content-Type: application/json
Authorization: Bearer <VTX_TOKEN>
```

```json
{
  "model": "xring-ai1.0:0.8b",
  "messages": [
    {"role": "system", "content": "你是一个乐于助人的助手。"},
    {"role": "user", "content": "介绍一下 Vitual XRing。"}
  ],
  "max_tokens": 512,
  "temperature": 0.7
}
```

支持 `tools`、`tool_choice`、`stream: true`（SSE）。文本输入；不支持图像输入。

## Anthropic Messages

```http
POST https://xai.caldson.us.ci/v1/messages
x-api-key: <VTX_TOKEN>
anthropic-version: 2023-06-01
content-type: application/json
```

```json
{
  "model": "xring-ai1.0:0.8b",
  "max_tokens": 512,
  "messages": [{"role": "user", "content": "你好"}],
  "tools": [{"name": "web-search", "description": "搜索互联网", "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}]
}
```

Anthropic 协议支持 Tools。响应为：

```json
{"id":"msg_...","type":"message","role":"assistant","model":"xring-ai1.0:0.8b","content":[{"type":"text","text":"..."}],"stop_reason":"end_turn","usage":{"input_tokens":12,"output_tokens":34}}
```

## 内置 Tools

云端：

- `web-search`：搜索互联网，优先 Bing，备选百度。
- `web-fetch`：获取网页正文。

XAI Desktop 本地 / 外部模型（工具始终启用）：

- `web-search`、`web-fetch`
- `file-read`（`path`、可选 `start_line` / `end_line`）、`file-write`（`description`、`path`、`content`、可选 `mode`）、`list-dir`
- `run-command`（`description`、`command`，使用 PowerShell 执行；安全模式下需要用户在界面中确认后才会执行）
- `git-commit`（`description`、`message`，可选 `files` / `add_all`）
- `git-push`、`git-fetch`、`git-pull`（`description`，可选 `remote` / `branch`；安全模式下需要确认）

AI 调用工具时，Desktop 会在回答上方显示工具行：写入显示路径与 `+N -M`（二进制显示「二进制」）；读取显示路径与起止行（起止行可省略）；执行命令显示描述与 PowerShell 标记；Git 操作可在「▽详情」中查看本次提交/推送/拉取/获取的 commit 编号、名称、描述。

Desktop 权限档位：

| 档位 | 说明 |
|---|---|
| 只读（`read-only`） | 只能读取、搜索、获取网页；不能写文件，不能运行命令或 git 操作 |
| 安全读写（`sandbox-workspace-access`） | 仅工作区读写；运行命令、git 提交/推送/拉取/获取需要确认 |
| 读写（`workspace-access`，默认） | 仅工作区读写；可运行命令和 git 操作 |
| 安全完全（`sandbox-full-access`） | 任意路径读写；运行命令、git 提交/推送/拉取/获取需要确认 |
| 完全（`full-access`） | 任意路径读写；可运行命令和 git 操作 |

XAI Desktop 支持引用本地文件、添加工作区文件夹、多会话与新对话、会话折叠在所属工作区下；界面为浅色模式，不提供 Tools 开关（工具默认启用）。本地模型和外部模型免费；使用云端 `xai.caldson.us.ci/v1/` 需要登录 VTX 或粘贴 API Key。控制台中的消费预算功能仅作用于云端 API。

## 能力

| 能力 | 支持 |
|---|---|
| 文本 | 支持 |
| 图像输入 | 不支持 |
| Anthropic Tools | 支持 |

## 计费（AI 聊天 vs 开发 API）

当前模型 `xring-ai1.0:0.8b`：

- **AI 聊天限免**：Vitual XRing AI 聊天页面和 XAI Desktop 云端聊天（使用 VTX 登录 Token）在 **2027-01-10 23:59:59（Asia/Shanghai）前免费**，不扣 VTX。
- **开发 API 付费**：通过 API Key 的调用，以及不带聊天渠道标记的普通 `/v1` 调用，按输入 **0.05 VTX / 字符**、输出 **0.05 VTX / 字符**计费；API Key 调用始终付费，不因限免期免费。
- 不区分峰谷价格；按发送的消息字符数与模型回复字符数计费，向上取整到 0.01 VTX。

响应中的 `xai_billing` 会包含：

- `free`（本次是否按 AI 聊天限免）、`free_until`（AI 聊天限免截止时间）
- `charge_cents` / `charge`（本次实际扣费；AI 聊天限免期间为 0）
- `title` / `description`（扣款记录标题与描述）

AI 聊天限免期间扣款记录标题为 `XRing AI 1.0 限时免费`，描述为 `限免期间不扣费`；常规开发 API 和限免结束后的标题为 `XRing AI 1.0`，描述为 `输入N字符 输出 M字符`。

本地 XAI Desktop 使用本地 `xring-ai1.0:0.8b` 或外部模型免费；云端聊天与开发 API 按上述规则计费。

## 错误

| HTTP | error | 含义 |
|---|---|---|
| 400 | `bad_request` | 请求格式错误 |
| 401 | `unauthorized` | 缺少或无效 VTX Token |
| 402/400 | `insufficient_funds` | VTX 余额不足 |
| 429 | `rate_limited` | 请求过于频繁 |
| 500/502 | `upstream_error` | 模型或上游错误 |

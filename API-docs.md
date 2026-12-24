# XAI API 文档

> 交互版（中文 / English / 日本語，curl / Python / Node.js 代码切换）：<https://xai.caldson.us.ci/api-docs/>  
> 控制台：<https://xai.caldson.us.ci/index.html>  
> Base URL：`https://xai.caldson.us.ci/v1/`

XRing AI 2.0（Beta）与 legacy 1.0 的云端 API。兼容 OpenAI Chat Completions 与 Anthropic Messages，支持流式响应（SSE）、内置联网工具、API Key、用量查询和预算。

## 目录

- [版本状态](#版本状态)
- [概述](#概述)
- [快速开始](#快速开始)
- [认证](#认证)
- [模型与别名](#模型与别名)
- [计费规则](#计费规则)
- [OpenAI Chat Completions](#openai-chat-completions)
- [流式输出](#流式输出)
- [工具（web-search / web-fetch）](#工具web-search--web-fetch)
- [Anthropic Messages](#anthropic-messages)
- [用量查询](#用量查询)
- [预算](#预算)
- [API Key 管理](#api-key-管理)
- [错误码](#错误码)
- [常见问题](#常见问题)

## 版本状态

**图例：** 🟩Release On：已发布 | 🟦Developing：开发中 | 🟨Out of date：已过时 | 🟧End of life：模型已过时且不可用，API不再提供 | 🟪Pre-release：预发布

| 模型 | 2026/12/20 | 2026/12/21 | 2026/12/22 | 2026/12/23 | 2026/12/24 |
| --- | --- | --- | --- | --- | --- |
| XRing AI 2.1 |  |  |  |  | 🟦 developing |
| XRing AI 2.0 |  |  |  | 🟩 release on |  |
| XRing AI 1.0 |  |  | 🟨 out of date |  |  |
| XRing AI (legacy) |  |  |  |  | 🟧 end of life |

- **XRing AI 2.1 — developing**：仍在开发中，尚未发布，不在 `/v1/models` 中。
- **XRing AI 2.0 — release on**：当前发布版本，`0.5b` / `0.8b` 可用；`1b` 仍在规划中（尚未训练/发布）。
- **XRing AI 1.0 — out of date**：已过时，仅作为 legacy 兼容保留，后续将逐步退出。
- **XRing AI (legacy) — end of life**：旧版兼容线进入 end of life 阶段（路线图示意）。

> 2.1 与 legacy 行仅为路线图/生命周期示意，不代表已发布的模型 ID；当前可用模型以 `GET /v1/models` 为准。交互版文档顶部有对应的生命周期表格（中文 / English / 日本語）。
>
> Pre-release（预发布）阶段：当前表暂无模型处于该阶段。

## 概述

XAI 是 XRing 的云端模型服务。当前模型目录（以 `GET /v1/models` 为准）：

| 模型 ID | 名称 / 状态 | 说明 |
| --- | --- | --- |
| `xring-ai2.0:0.5b` | XRing AI 2.0 0.5B · 默认 · Beta | Qwen3.5-0.8B 基座 + 16 步 CPU LoRA（basic 数据）。0.5b 是产品档位名，不是真实参数量。 |
| `xring-ai2.0:0.8b` | XRing AI 2.0 0.8B · Beta | 同基座 + medium 数据 16 步 PoC；Vitual XRing 聊天使用此 ID。 |
| `xring-ai1.0:0.8b` | XRing AI 1.0 0.8B · legacy | 旧版模型；上游不可用时可能回退到 Workers AI（`xai_backend=workers-ai`）。 |
| `xring-ai2.0:1b` | 规划中 · 尚未发布 | 预计映射 Qwen3.5-2B；当前没有权重，请求返回 400 `model_not_available`。 |

**Beta 质量说明。** 2.0 的两个已发布模型都是 16 步 CPU LoRA PoC，尚未收敛，回答质量不稳定（复杂 SQL、日语等可能出错）。生产用途请自行评估并准备降级方案。`0.5b` / `0.8b` 实际都基于 Qwen3.5-0.8B（约 752M 参数）。

主要能力：

- OpenAI Chat Completions、Anthropic Messages，多轮消息；
- `stream:true` 返回 SSE；
- 内置 `web-search` / `web-fetch`，结果在 `xai_tool_events`；
- AI 聊天限免（至 2027-01-10 23:59:59 Asia/Shanghai）；开发 API 按字符计费；
- API Key 创建/硬删除、用量查询、每日/每周/每月预算。

## 快速开始

1. 登录[控制台](https://xai.caldson.us.ci/index.html)。调用开发 API 需在 **API Keys** 创建 Key（新格式：`xai-` + 32 字符），完整值只显示一次；旧 `xai_...` Key 仍可使用。
2. 设置环境变量：`XAI_BASE=https://xai.caldson.us.ci`，`XAI_TOKEN=<API Key>`。
3. 调用：

Python 依赖：`pip install openai anthropic httpx`（对话/流式/工具/模型列表用 `openai`，Anthropic 用 `anthropic`，管理接口 `/api/me/*` 用 `httpx`）。

```bash
curl "$XAI_BASE/v1/chat/completions" \
  -H "Authorization: Bearer $XAI_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"xring-ai2.0:0.5b","messages":[{"role":"user","content":"用一句话介绍你自己"}],"max_tokens":128}'
```

Python（`openai` SDK）：

```python
# pip install openai
import os
from openai import OpenAI

client = OpenAI(
    api_key=os.environ["XAI_TOKEN"],
    base_url="https://xai.caldson.us.ci/v1",
)
resp = client.chat.completions.create(
    model="xring-ai2.0:0.5b",
    messages=[{"role": "user", "content": "用一句话介绍你自己"}],
    max_tokens=128,
)
print(resp.choices[0].message.content)
print(resp.model_dump().get("xai_billing"))
```

Node.js（18+，保存为 `.mjs`）：

```js
const base = process.env.XAI_BASE || "https://xai.caldson.us.ci";
const token = process.env.XAI_TOKEN;
const res = await fetch(base + "/v1/chat/completions", {
  method: "POST",
  headers: { "Authorization": "Bearer " + token, "Content-Type": "application/json" },
  body: JSON.stringify({
    model: "xring-ai2.0:0.5b",
    messages: [{ role: "user", content: "用一句话介绍你自己" }],
    max_tokens: 128
  })
});
const data = await res.json();
console.log(data.choices[0].message.content);
console.log(data.xai_billing);
```

成功时返回 OpenAI 风格 `chat.completion`：`choices[0].message.content` 是回答；`xai_billing` 是计费；`xai_backend` 是 `upstream` 或 `workers-ai`。

> **免费聊天**：Vitual XRing 聊天页和 XAI Desktop 云端使用 VTX **会话 Token** 加 `X-XAI-Channel: chat`，限免期内不扣费。API Key 始终付费；`X-XAI-Channel: chat` 是给第一方聊天客户端的，不要用它绕过计费。

## 认证

每个请求都需要 Token，支持：

| Header | 值 | 用途 |
| --- | --- | --- |
| `Authorization` | `Bearer <token>` | 推荐；VTX 会话 Token 或 API Key（新 `xai-...`；旧 `xai_...` 兼容） |
| `x-api-key` | `<token>` | Anthropic SDK / 兼容写法 |
| `X-XAI-Channel` | `chat` | 仅第一方聊天客户端；配合 VTX 会话 Token 才触发限免 |

- **VTX 会话 Token**：登录 Vitual XRing / XAI 控制台获得。带 `X-XAI-Channel: chat` 时在限免期内免费；不带该 Header 或调用 Anthropic 仍按开发 API 计费。
- **API Key**：新 Key 格式为 `xai-` + 32 字符（如 `xai-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx`），控制台创建；旧 `xai_...` Key 仍可使用（legacy 兼容）。API Key 调用始终付费，不能享受聊天限免。

> **安全**：不要把 API Key 或 VTX Token 提交进 Git，也不要在浏览器前端直接放 API Key（CORS 允许所有来源）。浏览器端请用第一方聊天通道，或通过自己的后端转发。缺少、无效或过期 Token 返回 401。

## 模型与别名

`GET /v1/models` 返回当前可用的三个模型 ID：

```bash
curl "$XAI_BASE/v1/models" -H "Authorization: Bearer $XAI_TOKEN"
```

Python（`openai` SDK）：

```python
# pip install openai
import os
from openai import OpenAI

client = OpenAI(
    api_key=os.environ["XAI_TOKEN"],
    base_url="https://xai.caldson.us.ci/v1",
)
models = client.models.list()
print([m.id for m in models.data])
```

```json
{"object":"list","data":[{"id":"xring-ai2.0:0.5b","object":"model","owned_by":"xring","created":0},{"id":"xring-ai2.0:0.8b","object":"model","owned_by":"xring","created":0},{"id":"xring-ai1.0:0.8b","object":"model","owned_by":"xring","created":0}]}
```

| 请求中的 `model` | 归一化结果 |
| --- | --- |
| `xring-ai2.0`、`xring-ai2.0:latest`、`xring-ai2.0:0.5` | `xring-ai2.0:0.5b` |
| `xring-ai2.0:0.8` | `xring-ai2.0:0.8b` |
| `xring-ai1.0`、`xring-ai1.0:latest` | `xring-ai1.0:0.8b` |
| 其他 | 必须是已发布 ID；未知模型返回 404 `model_not_found` |

省略 `model` 时默认 `xring-ai2.0:0.5b`。失败行为：

- `xring-ai2.0:*` 上游不可用 → HTTP 502 `upstream_error`，**不会**回退 Workers AI；
- `xring-ai1.0:0.8b` 上游不可用 → 可能回退 Workers AI，`xai_backend=workers-ai`；
- `xring-ai2.0:1b` → HTTP 400 `model_not_available`。

## 计费规则

### AI 聊天限免

限免截止：**2027-01-10T23:59:59+08:00**（Asia/Shanghai）。同时满足以下条件才免费：

- 使用 **VTX 会话 Token**（不是 API Key；`xai-...` 与 legacy `xai_...` 均属 API Key）；
- 请求带 `X-XAI-Channel: chat`；
- 调用 OpenAI `/v1/chat/completions`（Anthropic `/v1/messages` 始终付费）。

免费调用返回 `xai_billing.free=true`、`charge="0.00"`、`title="XRing AI 2.0 限时免费"`（legacy 为 `XRing AI 1.0 限时免费`）。免费调用不扣 VTX、不检查预算、不写入 API 用量记录，也不出现在控制台趋势图/用量 API 中。

### 开发 API

- 输入 **0.05 VTX / 字符**，输出 **0.05 VTX / 字符**；
- 字符数按客户端发送的 messages / 模型返回内容计（Unicode 字符）；Worker 注入的身份与计费上下文不计入；
- 总额向上取整到 **0.01 VTX**（最低 0.01 VTX）；
- 当前**不区分峰谷**：`peak` 仅为兼容字段，`factor=1`；
- Anthropic `/v1/messages` 始终按开发 API 计费；
- 示例：输入 10 字符 + 输出 20 字符 → `(10+20) × 0.05 = 1.50 VTX`。

扣款标题：付费调用为 `XRing AI 2.0` / `XRing AI 1.0`；限免期间为对应的“限时免费”标题。

响应中的 `xai_billing`：

| 字段 | 说明 |
| --- | --- |
| `free` | 本次是否走聊天限免 |
| `free_until` | 限免截止时间（ISO 8601） |
| `peak` / `factor` | 峰谷兼容字段；当前 `peak=false`、`factor=1` |
| `input_cost` / `output_cost` / `total` | 输入、输出、合计（VTX） |
| `charge_cents` / `charge` | 实际扣款（分 / 两位小数字符串） |
| `billed` / `skipped` | 是否已扣款 / 是否跳过扣款（0 费或免费） |
| `title` / `description` | 扣款标题与说明 |
| `error` | 扣款失败时的错误（若有） |

> **预算**：每日/每周/每月预算只对**付费**调用生效，每次付费调用前检查，超出返回 402 `budget_exceeded`。免费聊天跳过预算检查。预算单位 VTX，0 表示不限制。

## OpenAI Chat Completions

`POST /v1/chat/completions`

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `model` | string | 可用模型 ID 或别名；默认 `xring-ai2.0:0.5b` |
| `messages` | array | 必填；OpenAI 消息格式（system/user/assistant/tool） |
| `max_tokens` | number | 默认 512；也接受 `max_completion_tokens` |
| `temperature` | number | 默认 0.7 |
| `stream` | boolean | true 时返回 SSE |
| `tools` | array | 可选；不传时 Worker 默认注入内置 web-search/web-fetch。服务端工具循环只执行这两个内置工具 |

响应字段：

- `id`、`object`、`created`、`model`（归一化 ID）；
- `choices[0].message.content`、`finish_reason`；
- `usage`：`prompt_tokens`、`completion_tokens`、`total_tokens`；
- `xai_billing`、`xai_backend`、`xai_tool_events`。

响应示例：

```json
{
  "id": "chatcmpl-...",
  "object": "chat.completion",
  "model": "xring-ai2.0:0.5b",
  "choices": [{"index": 0, "message": {"role": "assistant", "content": "..."}, "finish_reason": "stop"}],
  "usage": {"prompt_tokens": 123, "completion_tokens": 45, "total_tokens": 168},
  "xai_billing": {"free": false, "input_cost": 1.0, "output_cost": 1.1, "total": 2.1, "charge_cents": 210, "charge": "2.10", "title": "XRing AI 2.0", "billed": true},
  "xai_backend": "upstream",
  "xai_tool_events": []
}
```

多轮：把上一轮 assistant 消息加入 `messages` 即可：

```json
{
  "model": "xring-ai2.0:0.5b",
  "messages": [
    {"role": "user", "content": "用一句话介绍 Python"},
    {"role": "assistant", "content": "Python 是一种通用编程语言。"},
    {"role": "user", "content": "那它适合做什么？"}
  ],
  "max_tokens": 256
}
```

错误格式：`{"error":{"message":"...","type":"..."}}`。

## 流式输出

`"stream": true` 时返回 `text/event-stream`，每行 `data: ` 开头，以 `data: [DONE]` 结束。事件顺序：

1. `chat.completion.chunk`，`delta.role="assistant"`，带完整 `delta.content`；
2. `chat.completion.chunk`，`finish_reason="stop"`，带 `usage`；
3. `object:"xai.billing"` 事件，带 `xai_billing`、`xai_backend`、`xai_tool_events`；
4. `[DONE]`。

> **实现说明**：上游（本机 llama.cpp）是非流式调用；Worker 在拿到完整回答后一次性发送内容 delta，并非逐 token 推送。客户端仍应按标准 SSE 累积 `delta.content`。

```bash
curl -N "$XAI_BASE/v1/chat/completions" \
  -H "Authorization: Bearer $XAI_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"xring-ai2.0:0.5b","messages":[{"role":"user","content":"数到 5"}],"stream":true,"max_tokens":64}'
```

Python 流式读取（`openai` SDK）：

```python
# pip install openai
import os
from openai import OpenAI

client = OpenAI(
    api_key=os.environ["XAI_TOKEN"],
    base_url="https://xai.caldson.us.ci/v1",
)
stream = client.chat.completions.create(
    model="xring-ai2.0:0.5b",
    messages=[{"role": "user", "content": "数到 5"}],
    max_tokens=64,
    stream=True,
)
for chunk in stream:
    # 末尾的 xai.billing 是 XAI 扩展事件，SDK 会作为 object=xai.billing 的 chunk 返回
    if getattr(chunk, "object", None) == "xai.billing":
        print()
        print("[xai_billing]", chunk.model_dump().get("xai_billing"))
        continue
    choices = getattr(chunk, "choices", None) or []
    if choices and choices[0].delta.content:
        print(choices[0].delta.content, end="", flush=True)
print()
```

Node.js 的完整 SSE 解析示例见交互版文档（`/api-docs/` 的流式输出章节）。

## 工具（web-search / web-fetch）

请求未显式传 `tools` 且环境变量 `XAI_TOOLS_DEFAULT` 不为 `"false"` 时，Worker 自动注入：

- `web-search`：`query`（字符串）、`count`（默认 6）；
- `web-fetch`：`url`（字符串）、`max_chars`（默认 8000）。

工具循环最多 4 轮；每次调用与结果写入 `xai_tool_events`（`tool`、`status`、`args`、查询/URL/结果/错误等）。

```bash
curl "$XAI_BASE/v1/chat/completions" \
  -H "Authorization: Bearer $XAI_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model":"xring-ai2.0:0.8b","messages":[{"role":"user","content":"搜索 Python 官网并告诉我标题"}],"max_tokens":256}'
```

Python（`openai` SDK；服务端会自动注入内置 web 工具）：

```python
# pip install openai
import os
from openai import OpenAI

client = OpenAI(
    api_key=os.environ["XAI_TOKEN"],
    base_url="https://xai.caldson.us.ci/v1",
)
resp = client.chat.completions.create(
    model="xring-ai2.0:0.8b",
    messages=[{"role": "user", "content": "搜索 Python 官网并告诉我标题"}],
    max_tokens=256,
)
print(resp.choices[0].message.content)
print(resp.model_dump().get("xai_tool_events"))
```

> **自定义工具**：当前服务端工具执行器只识别内置 `web-search` / `web-fetch`；其他工具名得到 `unknown tool` 结果，不会执行自定义业务逻辑。自定义函数调用请在应用/代理层实现。2.0 Beta 对工具调用的稳定性有限，不能保证每次都会调用。

## Anthropic Messages

`POST /v1/messages`

支持 Anthropic 风格请求/响应，便于使用 Anthropic SDK。需要 `anthropic-version` 头（建议 `2023-06-01`）；认证可用 `x-api-key` 或 `Authorization: Bearer`。该接口**始终按开发 API 计费**，不享受聊天限免，也**不支持流式**（传 `stream:true` 仍返回普通 JSON）。

| 参数 | 说明 |
| --- | --- |
| `model` | 可用模型 ID 或别名；默认 `xring-ai2.0:0.5b` |
| `messages` | 必填；字符串内容或 text / tool_result / tool_use 等块 |
| `system` | 可选；字符串或 text 块数组 |
| `max_tokens` | 默认 512 |
| `temperature` | 默认 0.7 |
| `tools` | 可选；Anthropic 工具定义转为 OpenAI function 工具；服务端同样只执行内置 web 工具 |

响应为 `type:"message"`，包含 `content` 块（`text`；模型调用工具时为 `tool_use`）、`stop_reason`、`usage`，以及扩展字段 `xai_billing`、`xai_backend`、`xai_tool_events`。

```bash
curl "$XAI_BASE/v1/messages" \
  -H "x-api-key: $XAI_TOKEN" \
  -H "anthropic-version: 2023-06-01" \
  -H "Content-Type: application/json" \
  -d '{"model":"xring-ai2.0:0.5b","max_tokens":128,"messages":[{"role":"user","content":"用一句话介绍你自己"}]}'
```

Python（`anthropic` SDK；SDK 会自动发送 `anthropic-version` 头并使用 `/v1/messages`）：

```python
# pip install anthropic
import os
from anthropic import Anthropic

client = Anthropic(
    api_key=os.environ["XAI_TOKEN"],
    base_url="https://xai.caldson.us.ci",
)
msg = client.messages.create(
    model="xring-ai2.0:0.5b",
    max_tokens=128,
    messages=[{"role": "user", "content": "用一句话介绍你自己"}],
)
print("".join(getattr(block, "text", "") for block in msg.content))
print(msg.model_dump().get("xai_billing"))
```

## 用量查询

`GET /api/me/usage`，需要 VTX 会话 Token 或 API Key。

查询参数：`range` 可取 `24h`、`7d`、`30d`（默认）、`1y`、`custom`；`custom` 时传 `from` / `to`（毫秒时间戳）。

返回：`ok`、`range`、`from`、`to`、`summary`（`total_cost`、`total_tokens`、`prompt_tokens`、`completion_tokens`、`today_cost`、`all_time_cost`、`count`）、`budget`、`balance`、`username`、`records`。每条记录含 `at`、`time`（Asia/Shanghai 字符串）、`model`、`prompt_tokens`、`completion_tokens`、`input_chars`、`output_chars`、`cost`、`cost_cents`、`billed` 等，按时间倒序。

> **只包含付费记录**：免费 AI 聊天不写入用量记录，因此 `records`、`summary` 和控制台趋势图只统计付费开发 API。

```bash
curl "$XAI_BASE/api/me/usage?range=30d" -H "Authorization: Bearer $XAI_TOKEN"
```

Python（管理接口用 `httpx`；对话示例使用 `openai` / `anthropic`）：

```python
# 管理接口用 httpx；对话示例使用 openai / anthropic
# pip install httpx
import os
import httpx

base = os.environ.get("XAI_BASE", "https://xai.caldson.us.ci")
token = os.environ["XAI_TOKEN"]
r = httpx.get(
    base + "/api/me/usage",
    params={"range": "30d"},
    headers={"Authorization": "Bearer " + token},
    timeout=30,
)
r.raise_for_status()
data = r.json()
print(data["summary"])
print(len(data["records"]), "paid records")
```

## 预算

`GET /api/me/budget` 读取；`POST /api/me/budget` 设置每日/每周/每月预算（单位 VTX，`0` 表示不限制）。

```bash
curl "$XAI_BASE/api/me/budget" -H "Authorization: Bearer $XAI_TOKEN"
curl -X POST "$XAI_BASE/api/me/budget" \
  -H "Authorization: Bearer $XAI_TOKEN" -H "Content-Type: application/json" \
  -d '{"daily":5,"weekly":20,"monthly":50}'
```

Python（管理接口用 `httpx`；对话示例使用 `openai` / `anthropic`）：

```python
# 管理接口用 httpx；对话示例使用 openai / anthropic
# pip install httpx
import os
import httpx

base = os.environ.get("XAI_BASE", "https://xai.caldson.us.ci")
token = os.environ["XAI_TOKEN"]
h = {"Authorization": "Bearer " + token}
print(httpx.get(base + "/api/me/budget", headers=h, timeout=30).json())
r = httpx.post(
    base + "/api/me/budget",
    headers=h,
    json={"daily": 5, "weekly": 20, "monthly": 50},
    timeout=30,
)
r.raise_for_status()
print(r.json())
```

返回 `{"ok":true,"budget":{"daily":5,"weekly":20,"monthly":50}}`。预算只限制付费调用；超限返回 HTTP 402 `budget_exceeded`（Anthropic 为 `rate_limit_error`）。免费聊天不受预算影响。

## API Key 管理

管理接口需要 VTX 会话 Token。列表只返回未删除的 Key；**删除是硬删除**，删除后立即失效、不再出现在列表，且不能恢复。

新 Key 格式：`xai-` + 32 字符（如 `xai-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx`）；旧 `xai_...` Key 仍可使用（legacy 兼容）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/me/apikeys` | 列出当前用户未删除的 Key |
| POST | `/api/me/apikeys` | 创建；请求体 `{"name":"my-app"}`；完整 Key 仅在创建时返回 |
| DELETE | `/api/me/apikeys/{id}` | 硬删除；返回 `{"ok":true,"deleted":"<id>"}` |

```bash
curl -X POST "$XAI_BASE/api/me/apikeys" -H "Authorization: Bearer $XAI_TOKEN" \
  -H "Content-Type: application/json" -d '{"name":"my-app"}'
curl "$XAI_BASE/api/me/apikeys" -H "Authorization: Bearer $XAI_TOKEN"
curl -X DELETE "$XAI_BASE/api/me/apikeys/<id>" -H "Authorization: Bearer $XAI_TOKEN"
```

Python（管理接口用 `httpx`；对话示例使用 `openai` / `anthropic`）：

```python
# 管理接口用 httpx；对话示例使用 openai / anthropic
# pip install httpx
import os
import httpx

base = os.environ.get("XAI_BASE", "https://xai.caldson.us.ci")
token = os.environ["XAI_TOKEN"]
h = {"Authorization": "Bearer " + token}
created = httpx.post(
    base + "/api/me/apikeys",
    headers=h,
    json={"name": "my-app"},
    timeout=30,
).json()
print(created)
print(httpx.get(base + "/api/me/apikeys", headers=h, timeout=30).json())
key_id = created.get("id")
if not key_id and isinstance(created.get("key"), dict):
    key_id = created["key"].get("id")
if key_id:
    print(httpx.delete(base + "/api/me/apikeys/" + str(key_id), headers=h, timeout=30).json())
```

## 错误码

OpenAI 错误格式：`{"error":{"message":"...","type":"..."}}`；Anthropic 为 `{"type":"error","error":{"type":"...","message":"..."}}`。

| HTTP | type / 场景 | 说明 |
| --- | --- | --- |
| 400 | `bad_request` | 缺少 `messages`、JSON 格式错误等 |
| 400 | `model_not_available` | `xring-ai2.0:1b` 等尚未发布模型 |
| 401 | `unauthorized` / `authentication_error` | 缺少 Token、Token 无效或过期 |
| 402 | `budget_exceeded` | 超出每日/每周/每月预算（仅付费调用） |
| 404 | `model_not_found` | 未知模型 ID / 未知路径 |
| 502 | `upstream_error` | 真实模型上游不可用或返回错误；2.0 不回退 |

当前没有独立的 RPM/TPM 速率限制；实际限制来自预算、上游容量与超时。失败时的计费以 `xai_billing` 为准。

## 常见问题

**为什么聊天不扣费，但 API 调用扣费？**  
AI 聊天（Vitual XRing / XAI Desktop 云端）在限免期内使用 VTX 会话 Token + `X-XAI-Channel: chat`；API Key 与普通 `/v1` 调用属于开发 API，按字符计费。Anthropic 始终计费。

**1b 什么时候可用？**  
`xring-ai2.0:1b` 需要 Qwen3.5-2B，目前尚未训练/发布，不在 `/v1/models` 中，请求返回 400。当前 `0.5b` / `0.8b` 都基于 Qwen3.5-0.8B，不是 1B 参数模型。

**为什么 2.0 有时返回 502？**  
2.0 由本机 llama.cpp 实例经隧道提供；本机关机、休眠或隧道断开会返回 502，Worker 不会用 Workers AI 冒充 2.0。legacy 1.0 在同样情况下可能回退 Workers AI（`xai_backend=workers-ai`）。

**流式响应为什么一次才收到内容？**  
Worker 等上游完整回答后，再按 SSE 一次性发送内容 delta；兼容流式客户端，但不是逐 token 输出。

**免费聊天会记录用量吗？**  
不会。用量 API 与控制台趋势图只包含付费记录；`/api/me/usage` 默认最近 30 天。

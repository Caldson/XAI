# XAI API 文档

- AI ID：`xring-ai:0.8b`
- 云端 Base URL：`https://xai.caldson.us.ci/v1/`
- 本地 Base URL：`http://127.0.0.1:4350/v1/`（备用端口：4372、5050、8080）
- API 文档：`https://xai.caldson.us.ci/api-docs/`
- 协议：OpenAI Chat Completions、Anthropic Messages

## 认证

云端 API 使用 VTX 登录 Token：

```http
Authorization: Bearer <VTX_TOKEN>
```

也可以使用 `x-api-key: <VTX_TOKEN>`。本地 API 不需要认证。

## 模型列表

```http
GET /v1/models
```

```json
{"object":"list","data":[{"id":"xring-ai:0.8b","object":"model","owned_by":"xring"}]}
```

## OpenAI Chat Completions

```http
POST https://xai.caldson.us.ci/v1/chat/completions
Content-Type: application/json
Authorization: Bearer <VTX_TOKEN>
```

```json
{
  "model": "xring-ai:0.8b",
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
  "model": "xring-ai:0.8b",
  "max_tokens": 512,
  "messages": [{"role": "user", "content": "你好"}],
  "tools": [{"name": "web-search", "description": "搜索互联网", "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}]
}
```

Anthropic 协议支持 Tools。响应为：

```json
{"id":"msg_...","type":"message","role":"assistant","model":"xring-ai:0.8b","content":[{"type":"text","text":"..."}],"stop_reason":"end_turn","usage":{"input_tokens":12,"output_tokens":34}}
```

## 内置 Tools

- `web-search`：搜索互联网，优先 Bing，备选百度。
- `web-fetch`：获取网页正文。
- `file-edit`：编辑文件（XAI Desktop 本地工作区）。

XAI Desktop 额外支持 `file-edit` 等本地工具。

## 能力

| 能力 | 支持 |
|---|---|
| 文本 | 支持 |
| 图像输入 | 不支持 |
| Anthropic Tools | 支持 |

## 计费（仅云端 API）

计费时间按 Asia/Shanghai：

- 峰：周一~周五 9:00~12:59、16:00~17:59
- 谷：周一~周五 0:00~8:59、13:00~15:59、18:00~23:59；周六周日全天
- 峰价格为原价 2 倍，谷为原价

单价：

- 输入：0.01 VTX / 100 字符
- 输出：0.01 VTX / 100 字符
- Token：0.01 VTX / 10000 tok
- 算力：0.05 VTX / 10000 tok
- 缓存命中：0.01 VTX / 10000 缓存命中 tok

总价 = 输入 + 输出 + Token + 算力 + 缓存命中。

扣款记录：

- 标题：`XAI信息峰` 或 `XAI信息谷`
- 描述：`输入{输入花费} VTX 输出 {输出花费} VTX`

本地 XAI Desktop 使用本地 `xring-ai:0.8b` 或外部模型免费；云端 API 才扣 VTX。

## 错误

| HTTP | error | 含义 |
|---|---|---|
| 400 | `bad_request` | 请求格式错误 |
| 401 | `unauthorized` | 缺少或无效 VTX Token |
| 402/400 | `insufficient_funds` | VTX 余额不足 |
| 429 | `rate_limited` | 请求过于频繁 |
| 500/502 | `upstream_error` | 模型或上游错误 |

# 云端真实模型：xring-ai1.0:0.8b

目标：让 `https://xai.caldson.us.ci/v1/` 真正运行本地训练并合并的 `xring-ai1.0:0.8b`
（`Qwen/Qwen3.5-0.8B` + LoRA，Q8_0 GGUF），而不是 Workers AI 上的 Mistral-7B 代理模型。

## 当前状态（2026-12-23）

- `https://xai.caldson.us.ci/health` 返回 `"backend":"upstream"`。
- `/v1/chat/completions`、`/v1/messages`、SSE 流式、内置 web 工具均已用 VTX Token 实测；
  OpenAI 与 Anthropic 两种协议返回的模型身份都是 `xring-ai1.0:0.8b`。
- 真实推理发生在**本机**的 `llama.cpp` server（`127.0.0.1:8080`，同一份 Q8_0 GGUF），
  Cloudflare Worker 通过公网隧道转发请求并继续负责认证、VTX 计费、工具循环与 API 格式转换。
- 当前 Worker 的 `UPSTREAM_BASE_URL` 是 **Worker secret**，指向一个临时隧道地址；
  地址不进 Git。上游不可达时 Worker 自动回退到 Workers AI（`xai_backend` 字段会显示
  `"workers-ai"`，便于识别）。
- 因此：**本机关机 / 休眠 / 隧道退出时，云端会回退到 Workers AI，而不是返回 502**；
  想要真正 7×24 不依赖本机，需要 HF PRO（Docker Space）或 VPS，见下文。

## 一键启动（本机开机时）

前置：`worker/` 已 `npm install` 且 `wrangler` 已登录；`.tools/llama/llama-server.exe` 与
`models/xring-ai-0.8b-q8_0.gguf` 存在（首次准备见 `docs/cloud-model-plan.md` 第 3 节）。

```powershell
powershell -ExecutionPolicy Bypass -File cloud-model\start.ps1
```

脚本会：

1. 复用/生成 `.tools/llama-api-key.txt`（64 位 hex，不入库）；
2. 启动 `llama-server`（`--jinja --reasoning off --reasoning-budget 0`，thinking 关闭，4096 上下文）；
3. 若 `xring.caldson.us.ci` 的 DNS CNAME 已存在则启动 Cloudflare Named Tunnel，
   否则启动 tunnelmole 临时隧道；
4. 把当前上游 URL 与 API Key 写入 Worker secrets（`UPSTREAM_BASE_URL`、`UPSTREAM_API_KEY`）；
5. `wrangler deploy` 并检查 `/health` 的 `backend` 为 `upstream`。

停止：

```powershell
powershell -ExecutionPolicy Bypass -File cloud-model\stop.ps1
```

停止后 Worker 会在下一次请求自动回退到 Workers AI；重新启动脚本即可切回真实模型。

## 稳定公网入口（推荐，只差一条 DNS 记录）

已创建 Cloudflare Named Tunnel：

| 项 | 值 |
| --- | --- |
| 名称 | `xring-local` |
| Tunnel ID | `9dec0d33-f169-4182-8dc3-b3d373b53803` |
| ingress | `xring.caldson.us.ci` → `http://127.0.0.1:8080` |

需要在 Cloudflare 面板 → `caldson.us.ci` → DNS 添加（代理开启）：

```text
类型: CNAME
名称: xring
目标: 9dec0d33-f169-4182-8dc3-b3d373b53803.cfargotunnel.com
```

（完整主机名 `xring.caldson.us.ci`，橙色云 proxied。）

添加后：

```powershell
powershell -ExecutionPolicy Bypass -File cloud-model\start.ps1 -Tunnel named
```

脚本会把 `UPSTREAM_BASE_URL` 设为 `https://xring.caldson.us.ci/v1`。本机 DNS 拒绝
`argotunnel.com` SRV 查询，脚本已使用静态 edge IP 绕过（见 `docs/cloud-model-plan.md` 3.4）。
Named Tunnel 仍依赖本机常开。

## 真正的云端托管（不依赖本机）

当前账号的可行选项：

| 方案 | 状态 |
| --- | --- |
| Hugging Face Docker Space（免费 CPU） | 创建返回 **402**：需要 HF **PRO**；文件与脚本已就绪（`huggingface/space/`），开 PRO 后 `deploy.py` 一条命令上线 |
| Cloudflare Containers | 需要 Workers Paid；当前 free 计划不可用 |
| Cloudflare Workers AI 跑任意完整权重 | 不支持；无 Qwen3.5-0.8B，LoRA 仅支持白名单基座 |
| VPS（如 2 vCPU / 2 GB）跑 llama.cpp + Worker 反代 | 最稳的付费自托管方案，尚未配置 |

详细调研与命令见 `docs/cloud-model-plan.md`。

## 安全

- `UPSTREAM_BASE_URL`、`UPSTREAM_API_KEY` 是 Worker secrets，不写进 `wrangler.toml` 或 Git。
- `.tools/`、`.hf_home/` 已被忽略；不要提交 `llama-api-key.txt`、`tunnel-token.txt`、日志或下载的二进制。
- 隧道服务（tunnelmole / serveo）是第三方，会终止 TLS；只作为临时验证入口。稳定后请使用
  Cloudflare Named Tunnel，或 HF Space/VPS。
